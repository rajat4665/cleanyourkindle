import os
import stat
from pathlib import Path

import pytest
from conftest import make_epub, make_images

from cleanyourkindle import books


def names(paths):
    return [p.name for p in paths]


# ------------------------------------------------------------ folder walking
def test_calibre_library_yields_books_not_manga(tmp_path):
    lib = tmp_path / "Books"
    make_epub(lib / "Author A" / "Title One (1)" / "Title One.epub")
    (lib / "Author A" / "Title One (1)" / "cover.jpg").write_bytes(b"\xff\xd8")
    (lib / "Author A" / "Title One (1)" / "metadata.opf").write_text("<x/>")
    make_epub(lib / "Author B" / "Other (2)" / "Other.epub")
    (lib / "Author B" / "Other (2)" / "cover.jpg").write_bytes(b"\xff\xd8")

    items = books.collect(lib)
    assert names(items) == ["Title One.epub", "Other.epub"]
    assert all(books.kind(p) == "book" for p in items)


def test_manga_series_of_chapter_folders(tmp_path):
    series = tmp_path / "Berserk"
    make_images(series / "Ch 001")
    make_images(series / "Ch 002")
    (series / "Ch 003.cbz").write_bytes(b"PK")
    assert names(books.collect(series)) == ["Ch 001", "Ch 002", "Ch 003.cbz"]
    assert all(books.kind(p) == "comic" for p in books.collect(series))


def test_single_image_folder_is_one_volume(tmp_path):
    vol = make_images(tmp_path / "Vol. 1")
    assert books.collect(vol) == [vol]
    assert books.kind(vol) == "comic"


def test_mixed_folder_and_hidden_entries(tmp_path):
    mix = tmp_path / "Mixed"
    make_epub(mix / "novel.epub")
    (mix / "poster.png").write_bytes(b"\x89PNG")   # loose image next to a book: ignored
    make_images(mix / "Manga Vol 2")
    make_images(mix / "__MACOSX")
    make_images(mix / ".hidden")
    make_images(mix / "novel.sdr")
    assert names(books.collect(mix)) == ["Manga Vol 2", "novel.epub"]


def test_add_calibre_library_end_to_end(tmp_path, kindle):
    lib = tmp_path / "Books"
    make_epub(lib / "A" / "T" / "book.epub")
    (lib / "A" / "T" / "cover.jpg").write_bytes(b"\xff\xd8")
    out = books.add(kindle, [lib], "kt3")
    assert out == ["documents/books/book.epub"]
    assert not (kindle.root / "documents" / "manga").exists()


def test_unsupported_and_drm_files_skipped(tmp_path, kindle, capsys):
    make_epub(tmp_path / "locked.epub", '<EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>')
    (tmp_path / "notes.xyz").write_text("x")
    out = books.add(kindle, [tmp_path / "locked.epub", tmp_path / "notes.xyz"], "pw4")
    assert out == []
    log = capsys.readouterr().out
    assert "DRM-protected" in log and "unsupported" in log


def test_mobi_drm_header(tmp_path):
    def mobi(enc: int) -> Path:
        hdr = bytearray(200)
        hdr[78:82] = (100).to_bytes(4, "big")        # record 0 offset
        hdr[112:114] = enc.to_bytes(2, "big")         # encryption type at rec0 + 12
        p = tmp_path / f"b{enc}.azw3"
        p.write_bytes(bytes(hdr))
        return p
    assert not books.has_drm(mobi(0))
    assert books.has_drm(mobi(2))


def test_epub_rights_xml_is_drm(tmp_path):
    import zipfile
    p = make_epub(tmp_path / "adobe.epub")
    with zipfile.ZipFile(p, "a") as z:
        z.writestr("META-INF/rights.xml", "<rights/>")
    assert books.has_drm(p)


# ------------------------------------------------------------ KCC conversion
@pytest.fixture
def fake_kcc(tmp_path, monkeypatch):
    """A stand-in kcc-c2e that records its arguments and writes an output file."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "kcc-args.txt"
    script = bindir / "kcc-c2e"
    script.write_text(f"""#!/bin/sh
printf '%s\\n' "$@" > "{log}"
out=""; fmt=CBZ; prev=""
for a in "$@"; do
  [ "$prev" = "-o" ] && out="$a"
  [ "$prev" = "-f" ] && fmt="$a"
  prev="$a"
done
ext=$(echo "$fmt" | tr 'A-Z' 'a-z')
touch "$out/converted.$ext"
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return lambda: log.read_text().split("\n")


def test_manga_uses_rtl_and_model_profile(tmp_path, kindle, fake_kcc):
    vol = make_images(tmp_path / "One Piece v01")
    out = books.add(kindle, [vol], "kt3")
    args = fake_kcc()
    assert out == ["documents/manga/converted.cbz"]
    assert "-m" in args
    assert args[args.index("-p") + 1] == "K810"
    assert args[args.index("-f") + 1] == "CBZ"
    assert args[args.index("-t") + 1] == "One Piece v01"


def test_comics_ltr_and_stock_mobi(tmp_path, kindle, fake_kcc):
    vol = make_images(tmp_path / "Saga v1")
    out = books.add(kindle, [vol], "pw5", manga=False, stock=True)
    args = fake_kcc()
    assert out == ["documents/comics/converted.mobi"]
    assert "-m" not in args
    assert args[args.index("-p") + 1] == "KPW5"
    assert args[args.index("-f") + 1] == "MOBI"


def test_into_overrides_folder(tmp_path, kindle):
    make_epub(tmp_path / "a.epub")
    assert books.add(kindle, [tmp_path / "a.epub"], "pw4", collection="classics") == ["documents/classics/a.epub"]


def test_missing_kcc_gives_clear_error(tmp_path, kindle, monkeypatch):
    monkeypatch.setattr(books.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="kindlecomicconverter"):
        books.add(kindle, [make_images(tmp_path / "v")], "pw4")


# ------------------------------------------------------------ library counts
def test_library_counts_dotted_folders(kindle):
    docs = kindle.root / "documents"
    make_epub(docs / "top.epub")
    make_epub(docs / "books" / "a.epub")
    (docs / "manga").mkdir()
    (docs / "manga" / "x.cbz").write_bytes(b"PK")
    (docs / "Vol. 1").mkdir()
    (docs / "Vol. 1" / "y.cbz").write_bytes(b"PK")
    (docs / "top.sdr").mkdir()
    (docs / "top.sdr" / "metadata.epub.lua").write_text("")
    assert books.library(kindle) == {"books": 2, "manga": 1, "comics": 1}
