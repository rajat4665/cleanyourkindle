"""Add your own DRM-free books, comics and manga.

* EPUB/PDF/MOBI/AZW3/TXT/DJVU/FB2/CBZ go straight in (KOReader reads them all;
  the stock reader needs MOBI/AZW3/PDF/TXT — use --stock to convert EPUB with Calibre).
* Manga/comics (folders of images, .zip, .cbz, .cbr, .7z) are optimised for the
  Paperwhite screen with Kindle Comic Converter (`pip install kindlecomicconverter`):
  cropped, resized, right-to-left for manga, split double pages.

DRM-protected files are skipped: this tool does not remove DRM.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import firmware as fwm
from .device import Transport

BOOK_EXT = {".epub", ".pdf", ".mobi", ".azw3", ".azw", ".txt", ".djvu", ".fb2", ".kfx", ".docx", ".html"}
COMIC_EXT = {".cbz", ".cbr", ".cb7", ".zip", ".rar", ".7z"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
STOCK_OK = {".mobi", ".azw3", ".azw", ".pdf", ".txt", ".kfx"}


def _hidden(p: Path) -> bool:
    return p.name.startswith((".", "__MACOSX")) or p.name.endswith(".sdr")


def _is_volume(d: Path) -> bool:
    """A folder of page images with no books or archives anywhere inside = one comic volume."""
    if not any(f.is_file() and f.suffix.lower() in IMG_EXT for f in d.iterdir()):
        return False
    return not any(f.is_file() and f.suffix.lower() in BOOK_EXT | COMIC_EXT for f in d.rglob("*"))


def kind(p: Path) -> str:
    if p.is_dir():
        return "comic" if _is_volume(p) else "skip"
    s = p.suffix.lower()
    if s in BOOK_EXT:
        return "book"
    if s in COMIC_EXT:
        return "comic"
    return "skip"


def has_drm(p: Path) -> bool:
    s = p.suffix.lower()
    if s == ".epub":
        try:
            with zipfile.ZipFile(p) as z:
                if "META-INF/rights.xml" in z.namelist():
                    return True
                if "META-INF/encryption.xml" in z.namelist():
                    enc = z.read("META-INF/encryption.xml").decode("utf-8", "ignore")
                    # Font obfuscation (IDPF/Adobe) is allowed; any other algorithm is DRM.
                    font_only = ("idpf.org/2008/embedding", "ns.adobe.com/pdf/enc#RC")
                    algos = re.findall(r'Algorithm="([^"]+)"', enc)
                    return any(not any(f in a for f in font_only) for a in algos)
        except zipfile.BadZipFile:
            return False
    if s in (".azw", ".azw3", ".mobi"):
        head = p.read_bytes()[:4096] if p.stat().st_size else b""
        # MOBI header: encryption type at offset 12 of record 0 (after 78-byte PDB header + list)
        try:
            rec0 = int.from_bytes(head[78:82], "big")
            return int.from_bytes(head[rec0 + 12:rec0 + 14], "big") != 0
        except Exception:  # noqa: BLE001
            return False
    return False


def kcc(src: Path, out_dir: Path, profile: str, manga: bool, fmt: str) -> Path:
    exe = shutil.which("kcc-c2e")
    if not exe:
        raise RuntimeError("Kindle Comic Converter not found: run `pip install kindlecomicconverter`")
    cmd = [exe, "-p", profile, "-f", fmt, "-u", "-s", "-o", str(out_dir), str(src)]
    if manga:
        cmd.insert(1, "-m")
    title = src.stem if src.is_file() else src.name
    cmd[1:1] = ["-t", title]
    subprocess.run(cmd, check=True)
    outs = sorted(out_dir.iterdir(), key=lambda f: f.stat().st_mtime)
    if not outs:
        raise RuntimeError(f"KCC produced nothing for {src}")
    return outs[-1]


def calibre_convert(src: Path, out_dir: Path, ext: str = ".azw3") -> Path:
    exe = shutil.which("ebook-convert") or "/Applications/calibre.app/Contents/MacOS/ebook-convert"
    if not Path(exe).exists() and not shutil.which(exe):
        raise RuntimeError("Calibre not found (needed for --stock). Install from https://calibre-ebook.com")
    dst = out_dir / (src.stem + ext)
    subprocess.run([exe, str(src), str(dst)], check=True, capture_output=True)
    return dst


def collect(p: Path) -> list[Path]:
    """Expand a path into items to add: book files, comic archives, or image-folder volumes.

    A folder of images is one volume. Any other folder is walked, so a Calibre library
    (Author/Title/book.epub + cover.jpg) yields the books, and a manga series folder
    yields one item per chapter folder or archive. Loose images next to books are ignored.
    """
    if not p.is_dir():
        return [p]  # unsupported files are reported (not silently dropped) by add()
    if _is_volume(p):
        return [p]
    out: list[Path] = []
    for c in sorted(p.iterdir()):
        if _hidden(c):
            continue
        if c.is_dir():
            out += collect(c)
        elif kind(c) != "skip":
            out.append(c)
    return out


def add(t: Transport, paths: list[Path], model: str, *, manga: bool = True, stock: bool = False,
        collection: str | None = None, dry_run: bool = False, skip_existing: bool = False) -> list[str]:
    """Copy books / converted comics to the Kindle. Returns device paths written.
    skip_existing: leave out anything already on the Kindle (for repeated syncs of one folder)."""
    profile = fwm.MODELS.get(model, fwm.MODELS["pw4"])[2]
    files: list[Path] = []
    for p in paths:
        files += collect(p.expanduser())

    written = []
    with tempfile.TemporaryDirectory() as tmp:
        for f in files:
            k = kind(f)
            if k == "skip":
                print(f"  skip  {f.name} (unsupported type)")
                continue
            if f.is_file() and has_drm(f):
                print(f"  skip  {f.name} (DRM-protected; buy DRM-free or read it in the Kindle app)")
                continue
            sub = collection or ("manga" if (k == "comic" and manga) else "comics" if k == "comic" else "books")
            if skip_existing and t is not None:
                title = f.stem if f.is_file() else f.name   # what kcc() names its output
                names = [f.name] if k == "book" else [f"{title}{e}" for e in (".cbz", ".mobi", ".epub")]
                if k == "book" and stock and f.suffix.lower() not in STOCK_OK:
                    names = [f"{f.stem}.azw3"]
                if any(t.exists(f"documents/{sub}/{n}") for n in names):
                    continue
            if dry_run:
                print(f"  would add {f.name} -> documents/{sub}/ ({k})")
                continue
            out = Path(tempfile.mkdtemp(dir=tmp))
            if k == "comic":
                fmt = "MOBI" if stock else "CBZ"
                print(f"  convert {f.name} with KCC ({profile}, {'manga RTL' if manga else 'LTR'}, {fmt})")
                result = kcc(f, out, profile, manga, fmt)
            elif stock and f.suffix.lower() not in STOCK_OK:
                print(f"  convert {f.name} to AZW3 with Calibre")
                result = calibre_convert(f, out)
            else:
                result = f
            rel = f"documents/{sub}/{result.name}"
            t.put(result, rel)
            written.append(rel)
            print(f"  added {rel}")
    if written:
        print(f"{len(written)} item(s) added. Open KOReader > File browser > documents/, "
              "or the stock Library (it rescans after you eject).")
    return written


def library(t: Transport) -> dict[str, int]:
    """Count books/comics/manga under documents/ (one folder level deep)."""
    counts: dict[str, int] = {}

    def tally(names: list[str], sub: str) -> None:
        for name in names:
            ext = Path(name).suffix.lower()
            if ext in BOOK_EXT | COMIC_EXT:
                key = "manga" if sub == "manga" else "comics" if ext in COMIC_EXT else "books"
                counts[key] = counts.get(key, 0) + 1

    top = t.listdir("documents")
    tally(top, "")
    for sub in top:
        # Anything without a book/comic extension is a folder ("Vol. 1" has a fake suffix).
        if Path(sub).suffix.lower() not in BOOK_EXT | COMIC_EXT and not sub.endswith(".sdr") \
                and not sub.startswith("."):
            tally(t.listdir(f"documents/{sub}"), sub)
    return counts
