import datetime as dt
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cleanyourkindle import books, firmware as fw  # noqa: E402
from cleanyourkindle.device import USB  # noqa: E402


def test_methods_for_user_firmware():
    keys = [m.key for m in fw.methods_for("5.16.2.1.1")]
    assert keys == ["winterbreak", "languagebreak"]


def test_methods_boundaries():
    assert [m.key for m in fw.methods_for("5.16.3")] == ["winterbreak"]
    assert [m.key for m in fw.methods_for("5.18.0.2")] == ["winterbreak"]
    assert [m.key for m in fw.methods_for("5.18.1")] == ["adbreak"]
    assert [m.key for m in fw.methods_for("Kindle 5.14.1 (12345)")][-1] == "languagebreak"


def test_koreader_flavour():
    assert fw.koreader_flavour("5.16.2.1.1") == "kindlepw2"
    assert fw.koreader_flavour("5.16.3") == "kindlehf"
    assert fw.koreader_flavour("5.17.1") == "kindlehf"


def _epub(path: Path, encryption: str | None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        if encryption:
            z.writestr("META-INF/encryption.xml", encryption)


def test_drm_detection(tmp_path):
    clean, fonts, drm = tmp_path / "a.epub", tmp_path / "b.epub", tmp_path / "c.epub"
    _epub(clean, None)
    _epub(fonts, '<EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/>')
    _epub(drm, '<EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>')
    assert not books.has_drm(clean)
    assert not books.has_drm(fonts)
    assert books.has_drm(drm)


def test_add_books_over_usb(tmp_path):
    kindle = tmp_path / "Kindle"
    (kindle / "documents").mkdir(parents=True)
    src = tmp_path / "in"
    src.mkdir()
    _epub(src / "novel.epub", None)
    (src / "notes.xyz").write_text("x")
    out = books.add(USB(kindle), [src], "pw4")
    assert out == ["documents/books/novel.epub"]
    assert (kindle / "documents/books/novel.epub").exists()
    assert books.library(USB(kindle)) == {"books": 1}


def test_dashboard_renders(tmp_path):
    from cleanyourkindle import dashboard
    db = tmp_path / "s.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE book(id INTEGER PRIMARY KEY, title TEXT, authors TEXT, pages INTEGER);
        CREATE TABLE page_stat_data(id_book INTEGER, page INTEGER, start_time INTEGER, duration INTEGER);
        INSERT INTO book VALUES (1, 'Vagabond Vol. 3', 'Takehiko Inoue', 200);""")
    now = int(dt.datetime.now().timestamp())
    con.execute("INSERT INTO page_stat_data VALUES (1, 120, ?, 1800)", (now,))
    con.commit()
    con.close()
    cfg = dashboard.load_config(None)
    for row in cfg["rows"]:
        for w in row["widgets"]:
            if w["type"] == "weather":
                w["_data"] = {"current": {"temperature_2m": 21.4, "weather_code": 2,
                                          "relative_humidity_2m": 40, "wind_speed_10m": 9},
                              "daily": {"time": ["2026-12-05", "2026-12-06"], "weather_code": [2, 61],
                                        "temperature_2m_max": [24, 20], "temperature_2m_min": [11, 9]}}
    for model, size in (("pw4", (1072, 1448)), ("pw5", (1236, 1648))):
        img = dashboard.render(cfg | {"model": model}, stats_db=db, library={"books": 12, "manga": 30})
        assert img.size == size and img.mode == "L"
    assert dashboard.reading_stats(db)["current"]["pct"] == 60
