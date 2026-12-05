import datetime as dt
import sqlite3

import pytest

from cleanyourkindle import cli, dashboard


def _stats_db(path, days_ago: list[int]):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE book(id INTEGER PRIMARY KEY, title TEXT, authors TEXT, pages INTEGER);
        CREATE TABLE page_stat_data(id_book INTEGER, page INTEGER, start_time INTEGER, duration INTEGER);
        INSERT INTO book VALUES (1, 'Dune', 'Frank Herbert', 0);""")
    noon = dt.datetime.combine(dt.date.today(), dt.time(12))
    for d in days_ago:
        con.execute("INSERT INTO page_stat_data VALUES (1, 5, ?, 600)",
                    (int((noon - dt.timedelta(days=d)).timestamp()),))
    con.commit()
    con.close()
    return path


def test_stats_missing_db(tmp_path):
    st = dashboard.reading_stats(tmp_path / "nope.sqlite3")
    assert st == {"current": None, "today_min": 0, "week_min": 0, "streak": 0}
    assert dashboard.reading_stats(None)["streak"] == 0


def test_stats_db_without_tables(tmp_path):
    p = tmp_path / "empty.sqlite3"
    sqlite3.connect(p).close()
    assert dashboard.reading_stats(p)["current"] is None


def test_streak_counts_through_yesterday(tmp_path):
    st = dashboard.reading_stats(_stats_db(tmp_path / "s.db", [1, 2, 3]))
    assert st["streak"] == 3
    assert st["today_min"] == 0


def test_streak_with_today_and_gap(tmp_path):
    st = dashboard.reading_stats(_stats_db(tmp_path / "s.db", [0, 1, 3]))
    assert st["streak"] == 2
    assert st["today_min"] == 10


def test_zero_pages_book_does_not_divide_by_zero(tmp_path):
    st = dashboard.reading_stats(_stats_db(tmp_path / "s.db", [0]))
    assert st["current"]["pct"] == 0


def test_unknown_widget_and_empty_rows_render():
    img = dashboard.render({"rows": [{"widgets": [{"type": "nope"}]}, {"widgets": []}]}, "pw4")
    assert img.size == (1072, 1448)
    assert dashboard.render({}, "pw4").getextrema() == (255, 255)  # blank page


def test_landscape_output_matches_panel():
    img = dashboard.render({"landscape": True, "rows": [{"widgets": [{"type": "header"}]}]}, "kt3")
    assert img.size == (600, 800)


def test_weather_without_coordinates_does_not_fetch(monkeypatch):
    monkeypatch.setattr(dashboard, "fetch_weather", lambda *a: pytest.fail("network used"))
    dashboard.render({"rows": [{"widgets": [{"type": "weather"}]}]}, "pw4")


def test_weather_failure_is_shown_not_raised(monkeypatch):
    def boom(*a):
        raise OSError("offline")
    monkeypatch.setattr(dashboard, "fetch_weather", boom)
    dashboard.render({"rows": [{"widgets": [{"type": "weather", "lat": 1, "lon": 2}]}]}, "pw4")


def test_output_uses_16_grey_levels():
    img = dashboard.render(dashboard.load_config(None) | {"rows": [{"widgets": [{"type": "calendar"}]}]}, "pw4")
    used = {v for v, n in enumerate(img.histogram()) if n}
    assert used <= {i * 17 for i in range(16)}


def test_image_widget_missing_file():
    dashboard.render({"rows": [{"widgets": [{"type": "image", "path": "/nope.png"}]}]}, "pw4")


def test_default_layout_only_uses_known_widgets():
    cfg = dashboard.load_config(None)
    types = {w["type"] for r in cfg["rows"] for w in r["widgets"]}
    assert types <= set(dashboard.WIDGETS)


def test_broken_layout_gives_clear_cli_error(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("rows = [ {")
    with pytest.raises(SystemExit, match="not valid TOML"):
        cli.main(["dashboard", "--preview", "--config", str(bad), "--out", str(tmp_path / "o.png")])


def test_cli_preview_writes_png(tmp_path):
    out = tmp_path / "o.png"
    cli.main(["detect", "--model", "kt3", "--firmware", "5.16.2.1.1"])
    good = tmp_path / "ok.toml"
    good.write_text('[[rows]]\nwidgets = [{ type = "header" }]\n')
    cli.main(["dashboard", "--preview", "--config", str(good), "--out", str(out)])
    from PIL import Image
    assert Image.open(out).size == (600, 800)
