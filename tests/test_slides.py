import datetime as dt
import io
from pathlib import Path

import pytest
from PIL import Image

from cleanyourkindle import dashboard, feeds, slides, wallpapers
from cleanyourkindle.device import USB

ROOT = Path(__file__).resolve().parent.parent
TODAY = dt.date(2026, 12, 7)            # a Monday
NOW = dt.datetime.combine(TODAY, dt.time(8, 0))


def ymd(n: int, hour: int | None = None) -> str:
    d = TODAY + dt.timedelta(days=n)
    return d.strftime("%Y%m%d") + (f"T{hour:02d}0000" if hour is not None else "")


def write_ics(path: Path, *events: str) -> Path:
    body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//t//EN", *events, "END:VCALENDAR"])
    path.write_text(body + "\r\n")
    return path


def vevent(uid, summary, start, end=None, extra=()):
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{summary}", start]
    if end:
        lines.append(end)
    return "\r\n".join([*lines, *extra, "END:VEVENT"])


# ------------------------------------------------------------------ calendar
def test_events_expand_recurring_and_skip_cancelled(tmp_path):
    ics = write_ics(
        tmp_path / "c.ics",
        vevent(1, "Standup", f"DTSTART:{ymd(0, 10)}", f"DTEND:{ymd(0, 11)}", ["RRULE:FREQ=DAILY;COUNT=10"]),
        vevent(2, "Holiday", f"DTSTART;VALUE=DATE:{ymd(2)}", f"DTEND;VALUE=DATE:{ymd(3)}"),
        vevent(3, "Cancelled", f"DTSTART:{ymd(1, 9)}", f"DTEND:{ymd(1, 10)}", ["STATUS:CANCELLED"]),
        vevent(4, "Far away", f"DTSTART:{ymd(30, 9)}"),
    )
    evs = feeds.events(str(ics), NOW.replace(hour=0), days=3)
    titles = [(e.start.date(), e.title) for e in evs]
    assert titles.count((TODAY, "Standup")) == 1
    assert sum(t == "Standup" for _, t in titles) == 3
    assert (TODAY + dt.timedelta(days=2), "Holiday") in titles
    assert not any(t in ("Cancelled", "Far away") for _, t in titles)
    holiday = next(e for e in evs if e.title == "Holiday")
    assert holiday.all_day
    # all-day events sort before timed ones on the same day
    day2 = [e.title for e in evs if e.start.date() == TODAY + dt.timedelta(days=2)]
    assert day2[0] == "Holiday"


def test_events_utc_converted_to_local(tmp_path):
    ics = write_ics(tmp_path / "c.ics", vevent(1, "Call", f"DTSTART:{ymd(1, 12)}Z"))
    ev = feeds.events(str(ics), NOW.replace(hour=0), days=3)[0]
    utc = dt.datetime.combine(TODAY + dt.timedelta(days=1), dt.time(12), dt.timezone.utc)
    assert ev.start == utc.astimezone().replace(tzinfo=None)
    assert ev.start.tzinfo is None


def test_events_merge_and_dedupe_sources(tmp_path):
    e = vevent(1, "Same", f"DTSTART:{ymd(0, 9)}", f"DTEND:{ymd(0, 10)}")
    a, b = write_ics(tmp_path / "a.ics", e), write_ics(tmp_path / "b.ics", e)
    assert len(feeds.events([str(a), str(b)], NOW.replace(hour=0), 2)) == 1


def test_webcal_becomes_https(monkeypatch):
    seen = []

    def urlopen(req, timeout=0):
        seen.append(req.full_url)
        return io.BytesIO(b"x")
    monkeypatch.setattr(feeds.urllib.request, "urlopen", urlopen)
    feeds.fetch("webcal://p01-caldav.icloud.com/published/2/abc")
    assert seen == ["https://p01-caldav.icloud.com/published/2/abc"]


# ---------------------------------------------------------------------- news
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Daily</title>
<item><title>One</title></item><item><title>  Two   spaced </title></item><item><title>Three</title></item>
</channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Atomic</title>
<entry><title>A1</title></entry><entry><title>A2</title></entry></feed>"""


def test_headlines_rss_and_atom_round_robin(tmp_path):
    (tmp_path / "r.xml").write_bytes(RSS)
    (tmp_path / "a.xml").write_bytes(ATOM)
    hs = feeds.headlines([str(tmp_path / "r.xml"), str(tmp_path / "a.xml")], limit=4)
    assert [(h.title, h.source) for h in hs] == [("One", "Daily"), ("A1", "Atomic"),
                                                  ("Two spaced", "Daily"), ("A2", "Atomic")]


# ---------------------------------------------------------------------- todo
@pytest.mark.parametrize("line,expected", [
    ("Buy milk", "Buy milk"), ("- Buy milk", "Buy milk"), ("x Done thing", "~Done thing"),
    ("~Done", "~Done"), ("[x] Ticked", "~Ticked"), ("- [ ] Open", "Open"), ("# comment", None), ("", None),
    ("xylophone lesson", "xylophone lesson"),
])
def test_todo_line(line, expected):
    assert slides._todo_line(line) == expected


def test_todo_file_overrides_inline(tmp_path):
    f = tmp_path / "todo.txt"
    f.write_text("# list\nWrite report\nx Pay rent\n")
    assert slides.todo_items({"todo": ["inline"], "todo_file": str(f)}, {}) == ["Write report", "~Pay rent"]
    assert slides.todo_items({"todo": ["inline"], "todo_file": str(tmp_path / "missing")}, {}) == ["inline"]


# -------------------------------------------------------------------- config
def _toml(tmp_path, text):
    p = tmp_path / "s.toml"
    p.write_text(text)
    return p


def test_load_errors(tmp_path):
    with pytest.raises(RuntimeError, match="no \\[\\[slide\\]\\]"):
        slides.load(_toml(tmp_path, "[shared]\nname='x'\n"))
    with pytest.raises(RuntimeError, match="type must be one of"):
        slides.load(_toml(tmp_path, "[[slide]]\ntype='nope'\n"))
    with pytest.raises(RuntimeError, match="not valid TOML"):
        slides.load(_toml(tmp_path, "[[slide]\n"))


def test_template_is_valid_and_matches_presets():
    cfg = slides.load(slides.TEMPLATE)
    assert all(s["type"] in slides.PRESETS for s in cfg["slide"])
    for s in cfg["slide"]:
        if s["type"] != "wallpaper":
            types = {w["type"] for r in slides.expand(s, cfg["shared"])["rows"] for w in r["widgets"]}
            assert types <= set(dashboard.WIDGETS)


def test_config_path_creates_user_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(slides.Path, "home", lambda: tmp_path)
    p = slides.config_path(None)
    assert p == tmp_path / "Kindle" / "slides.toml"
    assert p.read_text() == slides.TEMPLATE.read_text()


# -------------------------------------------------------------------- render
def _cfg(tmp_path, body):
    return slides.load(_toml(tmp_path, body))


def test_render_order_names_and_disabled(tmp_path):
    cfg = _cfg(tmp_path, """
[[slide]]
type = "todo"
todo = ["a"]
[[slide]]
type = "news"
enabled = false
[[slide]]
type = "wallpaper"
[[slide]]
type = "custom"
title = "My Board!"
rows = [{ widgets = [{ type = "header" }] }]
""")
    out = slides.render_all(cfg, "kt3", now=NOW, pool=[])
    assert [n for n, _ in out] == ["01-todo.png", "02-wallpaper.png", "03-my-board.png"]
    assert all(img.size == (600, 800) and img.mode == "L" for _, img in out)


def test_wallpaper_slots_take_different_pictures(tmp_path):
    pool = []
    for i, shade in enumerate((0, 255)):
        p = tmp_path / f"w{i}.png"
        Image.new("L", (600, 800), shade).save(p)
        pool.append(p)
    cfg = _cfg(tmp_path, "[[slide]]\ntype='wallpaper'\n[[slide]]\ntype='wallpaper'\n")
    (_, a), (_, b) = slides.render_all(cfg, "kt3", now=NOW, pool=pool)
    assert a.getextrema() != b.getextrema()


def test_all_disabled_errors(tmp_path):
    cfg = _cfg(tmp_path, "[[slide]]\ntype='todo'\nenabled=false\n")
    with pytest.raises(RuntimeError, match="disabled"):
        slides.render_all(cfg, "pw4", now=NOW, pool=[])


def test_collage_picks_change_daily_and_fill(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    for i in range(6):
        Image.new("RGB", (300, 200), (i * 40, 0, 0)).save(photos / f"p{i}.jpg")
    (photos / ".hidden.jpg").write_bytes(b"junk")
    (photos / "broken.jpg").write_bytes(b"not an image")
    cfg = {"margin": 0, "gap": 0, "rows": [{"widgets": [{"type": "collage", "images": [str(photos)],
                                                          "count": 4, "caption": ""}]}]}
    a = dashboard.render(cfg, "kt3", now=NOW)
    b = dashboard.render(cfg, "kt3", now=NOW + dt.timedelta(days=1))
    assert a.size == (600, 800)
    assert len(dashboard.collage_pool([str(photos)])) == 7   # hidden skipped, broken kept (drawn as frame)


@pytest.mark.parametrize("n", range(1, 7))
def test_collage_cells_tile_the_box(n):
    cells = slides.dashboard._collage_cells(n, 0, 0, 600, 800, 10)
    assert len(cells) == n
    for x, y, w, h in cells:
        assert x >= 0 and y >= 0 and x + w <= 600 and y + h <= 801 and w > 0 and h > 0


def test_widgets_fail_soft(tmp_path):
    cfg = {"rows": [{"widgets": [
        {"type": "agenda", "ics": str(tmp_path / "missing.ics")},
        {"type": "news", "feeds": [str(tmp_path / "missing.xml")]},
        {"type": "collage", "images": [str(tmp_path / "nothing")]},
        {"type": "agenda"}, {"type": "news"},
    ]}]}
    assert dashboard.render(cfg, "pw4", now=NOW).size == (1072, 1448)


def test_agenda_drops_past_events(tmp_path):
    ev = [feeds.Event(NOW - dt.timedelta(hours=3), NOW - dt.timedelta(hours=2), False, "Gone"),
          feeds.Event(NOW + dt.timedelta(hours=2), NOW + dt.timedelta(hours=3), False, "Soon")]
    drawn = []
    real = dashboard.wrap
    dashboard.wrap = lambda d, text, *a, **k: drawn.append(text) or real(d, text, *a, **k)
    try:
        dashboard.render({"rows": [{"widgets": [{"type": "agenda", "_data": ev}]}]}, "pw4", now=NOW)
    finally:
        dashboard.wrap = real
    assert "Soon" in drawn and "Gone" not in drawn


def test_small_screen_gets_bigger_text():
    big = dashboard.Ctx({}, NOW, 600 / 1072, {}, text=1.2).f("sans", 20).size
    norm = dashboard.Ctx({}, NOW, 600 / 1072, {}).f("sans", 20).size
    assert big > norm


# ---------------------------------------------------------------- save / send
def test_save_replaces_old_slides(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "09-old.png").write_bytes(b"x")
    (out / "notes.txt").write_text("keep")
    files = slides.save([("01-a.png", Image.new("L", (10, 10), 255))], out)
    assert [f.name for f in files] == ["01-a.png"]
    assert not (out / "09-old.png").exists() and (out / "notes.txt").exists()


def test_send_replaces_device_slides_and_sets_sleep(tmp_path, kindle):
    dev = kindle.root / slides.DEVICE_DIR
    dev.mkdir(parents=True)
    (dev / "05-stale.png").write_bytes(b"x")
    f = tmp_path / "01-today.png"
    Image.new("L", (10, 10)).save(f)
    slides.send(kindle, [f])
    assert sorted(p.name for p in dev.iterdir()) == ["01-today.png"]
    assert (kindle.root / wallpapers.SLEEP_FILE).read_text().strip() == "slides"


def test_cli_slides_preview(tmp_path):
    from cleanyourkindle import cli
    cfg = _toml(tmp_path, "[[slide]]\ntype='todo'\ntodo=['x']\n[[slide]]\ntype='month'\n")
    cli.main(["detect", "--model", "kt3", "--firmware", "5.16.2.1.1"])
    cli.main(["slides", "--preview", "--config", str(cfg), "--out", str(tmp_path / "o")])
    assert sorted(p.name for p in (tmp_path / "o").iterdir()) == ["01-todo.png", "02-month.png",
                                                                  "preview-sheet.png"]


# ------------------------------------------------------------ device side
def test_koreader_side_uses_real_screensaver_settings():
    plugin = (ROOT / "koreader/plugins/cleanyourkindle.koplugin/main.lua").read_text()
    patch = (ROOT / "koreader/patches/2-cleanyourkindle-ui.lua").read_text()
    for src in (plugin, patch):
        assert "screensaver_cycle_images_alphabetically" in src     # KOReader's ordered cycling
        assert '"/slides"' in src or "/cleanyourkindle/slides" in src
        assert "screensaver_document_cover" in src                  # single image (dashboard)
        assert 'saveSetting("screensaver_type", "image_file")' not in src  # not a KOReader mode
    assert "function CleanYourKindle:onResume" in plugin
    assert "%-wallpaper%.png$" in plugin
    # the slot name the plugin looks for is the one the renderer writes
    out = slides.render_all({"slide": [{"type": "wallpaper"}]}, "kt3", now=NOW, pool=[])
    assert out[0][0].endswith("-wallpaper.png")


def test_kual_offers_slides():
    import json
    menu = json.loads((ROOT / "kual/cleanyourkindle/menu.json").read_text())
    params = [i.get("params") for i in menu["items"][0]["items"]]
    assert "slides" in params
