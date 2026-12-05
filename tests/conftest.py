import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Never touch the real ~/.cleanyourkindle (state, downloads, backups)."""
    home = tmp_path / "ckhome"
    monkeypatch.setenv("CKINDLE_HOME", str(home))
    return home


@pytest.fixture
def kindle(tmp_path):
    """A fake USB-mounted Kindle."""
    from cleanyourkindle.device import USB
    root = tmp_path / "Kindle"
    (root / "documents").mkdir(parents=True)
    return USB(root)


def make_epub(path: Path, encryption: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        if encryption:
            z.writestr("META-INF/encryption.xml", encryption)
    return path


def make_images(folder: Path, n: int = 3) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (folder / f"{i:03}.jpg").write_bytes(b"\xff\xd8\xff")
    return folder
