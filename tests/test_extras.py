import io
import json

import pytest
from PIL import Image

from cleanyourkindle import checklist, freebooks, ops, wallpapers
from cleanyourkindle.device import State


def _png(size=(1920, 1080), color=(200, 30, 90)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


# --------------------------------------------------------------- wallpapers
def test_prepare_fills_screen_grayscale_and_rotates_landscape():
    out = wallpapers.prepare(Image.open(io.BytesIO(_png())), (600, 800))
    assert out.size == (600, 800) and out.mode == "L"


def test_wallpapers_from_folder_and_link_sent_and_sleep_set(kindle, tmp_path, monkeypatch):
    src = tmp_path / "pics"
    src.mkdir()
    (src / "a.png").write_bytes(_png())
    (src / "notes.txt").write_text("x")
    monkeypatch.setattr(wallpapers, "_fetch", lambda url, timeout=60: _png((800, 1200), (1, 2, 3)))
    done = wallpapers.add(kindle, [str(src), "https://example.org/b.jpg"], "kt3")
    assert len(done) == 2
    sent = list((kindle.root / wallpapers.DEVICE_DIR).glob("wp-*.png"))
    assert len(sent) == 2 and Image.open(sent[0]).size == (600, 800)
    assert (kindle.root / wallpapers.SLEEP_FILE).read_text().strip() == "wallpapers"


def test_bad_image_is_skipped_not_fatal(kindle, tmp_path):
    (tmp_path / "broken.jpg").write_bytes(b"not an image")
    (tmp_path / "ok.png").write_bytes(_png())
    assert len(wallpapers.add(kindle, [str(tmp_path)], "kt3")) == 1


def test_wallhaven_search_is_sfw_anime_only(monkeypatch):
    seen = []

    def fake(url, timeout=60):
        seen.append(url)
        return json.dumps({"data": [{"path": "https://w/1.jpg", "purity": "sfw"},
                                    {"path": "https://w/2.jpg", "purity": "sketchy"}],
                           "meta": {"last_page": 1}}).encode()
    monkeypatch.setattr(wallpapers, "_fetch", fake)
    assert wallpapers.search_wallhaven("naruto", 5) == ["https://w/1.jpg"]
    assert "purity=100" in seen[0] and "categories=010" in seen[0]


def test_no_images_is_an_error(kindle):
    with pytest.raises(RuntimeError):
        wallpapers.add(kindle, [], "kt3")


# --------------------------------------------------------------- free books
def test_free_books_downloads_epubs_into_folder(kindle, monkeypatch):
    page = {"next": None, "results": [
        {"id": 1661, "title": "The Adventures of Sherlock Holmes", "copyright": False,
         "authors": [{"name": "Doyle, Arthur Conan"}],
         "formats": {"application/epub+zip": "https://gutenberg/1661.epub"}},
        {"id": 2, "title": "No epub", "copyright": False, "authors": [], "formats": {"text/plain": "x"}},
    ]}
    monkeypatch.setattr(freebooks, "_get",
                        lambda url, timeout=60: json.dumps(page).encode() if "gutendex" in url else b"EPUB")
    sent = freebooks.add(kindle, "sherlock", 5)
    assert sent == ["The Adventures of Sherlock Holmes - Doyle.epub"]
    assert (kindle.root / "documents/Free Books" / sent[0]).read_bytes() == b"EPUB"


def test_free_book_filename_is_safe():
    assert freebooks.filename({"title": 'A/B: "c"', "author": "X, Y"}) == "A B - X.epub"


# ---------------------------------------------------------------- checklist
def test_checklist_next_step_on_fresh_kindle(kindle, capsys):
    checklist.show(kindle, State(model="kt3", firmware="5.16.2.1.1"))
    out = capsys.readouterr().out
    assert "[ ] Amazon updates blocked" in out
    assert "Next: Amazon updates blocked" in out


def test_checklist_after_setup(kindle, isolated_home, monkeypatch):
    from tests.test_ops import _peki_and_mrpi
    _peki_and_mrpi(isolated_home / "downloads" / "manual")
    st = State(model="kt3", firmware="5.16.2.1.1", jailbroken=True,
               history=["jailbroken with winterbreak (guided)"])
    ops.setup(kindle, st, with_koreader=False)
    got = {i.title: i.done for i in checklist.items(kindle, st)}
    assert got["Amazon updates blocked"] and got["KUAL (launcher) installed"]
    assert got["MRPI (package installer) installed"]
    assert got["KOReader installed"] is False


def test_checklist_without_kindle(capsys):
    checklist.show(None, State(firmware="5.16.2.1.1"))
    assert "[?]" in capsys.readouterr().out


def test_usb_put_removes_appledouble_twins(kindle, tmp_path):
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    (src / "bin" / "a.sh").write_text("x")
    (kindle.root / "ext/bin").mkdir(parents=True)
    (kindle.root / "ext/bin/._a.sh").write_bytes(b"junk")      # as macOS/FAT would leave it
    (kindle.root / "documents/._b.png").write_bytes(b"junk")
    f = tmp_path / "b.png"
    f.write_bytes(b"png")
    kindle.put(src, "ext")
    kindle.put(f, "documents/b.png")
    assert not list(kindle.root.rglob("._*"))
    assert (kindle.root / "ext/bin/a.sh").exists() and (kindle.root / "documents/b.png").exists()
