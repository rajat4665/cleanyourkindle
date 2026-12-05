import io
import json
import tarfile
import zipfile

import pytest

from cleanyourkindle import device, ops
from cleanyourkindle.device import State


# ------------------------------------------------------------ OTA + restore
def test_block_ota_removes_pending_update(kindle):
    (kindle.root / "update.bin").write_bytes(b"x")
    st = State(firmware="5.16.2.1.1")
    ops.block_ota(kindle, st)
    assert (kindle.root / ops.OTA_BLOCKER).is_dir()
    assert not (kindle.root / "update.bin").exists()
    assert st.ota_blocked and State.load().ota_blocked


def test_unblock_ota(kindle):
    st = State()
    ops.block_ota(kindle, st)
    ops.unblock_ota(kindle, st)
    assert not (kindle.root / ops.OTA_BLOCKER).exists()
    assert not st.ota_blocked


def test_restore_removes_only_our_files(kindle):
    st = State()
    ops.install_extras(kindle)
    (kindle.root / "koreader" / "patches" / "9-user-own.lua").write_text("-- mine")
    (kindle.root / "documents" / "keep.epub").write_text("x")
    ops.block_ota(kindle, st)
    assert (kindle.root / "koreader/plugins/cleanyourkindle.koplugin/main.lua").exists()
    assert (kindle.root / "koreader/plugins/cleanyourkindle.koplugin/_meta.lua").exists()
    ops.restore(kindle, st)
    r = kindle.root
    assert not (r / "koreader/plugins/cleanyourkindle.koplugin").exists()
    assert not (r / "extensions" / "cleanyourkindle").exists()
    assert not (r / "koreader" / "patches" / "2-cleanyourkindle-ui.lua").exists()
    assert not (r / ops.OTA_BLOCKER).exists()
    assert (r / "koreader" / "patches" / "9-user-own.lua").exists()
    assert (r / "documents" / "keep.epub").exists()


def test_install_extras_layout(kindle):
    ops.install_extras(kindle)
    r = kindle.root
    assert (r / "extensions/cleanyourkindle/menu.json").exists()
    assert (r / "extensions/cleanyourkindle/bin/show.sh").exists()
    assert (r / "koreader/patches/2-cleanyourkindle-ui.lua").exists()
    assert (r / "cleanyourkindle").is_dir()


def test_backup_copies_books_and_skips_system(kindle, isolated_home):
    (kindle.root / "documents" / "a.epub").write_text("book")
    (kindle.root / "system").mkdir()
    (kindle.root / "system" / "big.bin").write_text("x")
    dst = ops.backup(kindle)
    assert dst.is_relative_to(isolated_home)
    assert (dst / "documents" / "a.epub").read_text() == "book"
    assert not (dst / "system").exists()


# ------------------------------------------------------------ archives
def _tar(path, members: dict[str, bytes], prefix="./"):
    with tarfile.open(path, "w:gz") as t:
        for name, data in members.items():
            info = tarfile.TarInfo(prefix + name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return path


def test_stage_keeps_hidden_winterbreak_folder(tmp_path, kindle):
    arc = _tar(tmp_path / "WinterBreak.tar.gz", {
        ".active_content_sandbox/store/resource/cachedResources/index.html": b"<html>",
        "apps/tech.hackerdude.winterbreak/manifest.json": b"{}",
        "mesquito/main.js": b"//",
        ".DS_Store": b"junk",
    })
    placed = ops.stage_archive(kindle, arc)
    assert sorted(placed) == [".active_content_sandbox", "apps", "mesquito"]
    assert (kindle.root / ".active_content_sandbox/store/resource/cachedResources/index.html").exists()
    assert not (kindle.root / ".DS_Store").exists()


def test_stage_unwraps_single_folder(tmp_path, kindle):
    arc = _tar(tmp_path / "x.tar.gz", {"Pkg/apps/a.txt": b"a", "Pkg/mesquito/b.txt": b"b"}, prefix="")
    assert sorted(ops.stage_archive(kindle, arc)) == ["apps", "mesquito"]


def test_stage_keeps_koreader_folder(tmp_path, kindle):
    z = tmp_path / "koreader-kindlepw2-v1.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("koreader/koreader.sh", "#!/bin/sh")
    assert ops.stage_archive(kindle, z) == ["koreader"]


def test_zip_path_traversal_refused(tmp_path, kindle):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../../escape.txt", "x")
    with pytest.raises(RuntimeError, match="unsafe path"):
        ops.stage_archive(kindle, z)
    assert not (tmp_path / "escape.txt").exists()


# ------------------------------------------------------------ downloads
class _Resp(io.BytesIO):
    pass


def _fake_github(monkeypatch, assets, calls):
    rel = {"tag_name": "v9", "assets": [
        {"name": n, "size": 10, "browser_download_url": f"https://dl/{n}"} for n in assets]}

    def urlopen(req, timeout=0):
        url = getattr(req, "full_url", req)
        calls.append(url)
        return _Resp(json.dumps(rel).encode() if "api.github.com" in url else b"payload")
    monkeypatch.setattr(ops.urllib.request, "urlopen", urlopen)


@pytest.mark.parametrize("fw,expected", [("5.16.2.1.1", "koreader-kindlepw2-v9.zip"),
                                         ("5.17.1", "koreader-kindlehf-v9.zip")])
def test_fetch_picks_right_koreader_build(monkeypatch, fw, expected):
    from cleanyourkindle import firmware
    calls = []
    _fake_github(monkeypatch, ["koreader-kindle-v9.zip", "koreader-kindlehf-v9.zip",
                               "koreader-kindlepw2-v9.zip", "koreader-kobo-v9.zip"], calls)
    flav = firmware.koreader_flavour(fw)
    p = ops.fetch_release("koreader/koreader", rf"koreader-{flav}-v[\d.]+\.zip$")
    assert p.name == expected
    assert p.read_bytes() == b"payload"


def test_fetch_uses_cache(monkeypatch):
    calls = []
    _fake_github(monkeypatch, ["WinterBreak.tar.gz"], calls)
    ops.fetch_release("KindleModding/WinterBreak", r"WinterBreak.*\.tar\.gz$")
    ops.fetch_release("KindleModding/WinterBreak", r"WinterBreak.*\.tar\.gz$")
    assert sum("dl/" in c for c in calls) == 1  # file downloaded once, API asked twice


def test_fetch_missing_asset(monkeypatch):
    _fake_github(monkeypatch, ["other.zip"], [])
    with pytest.raises(RuntimeError, match="no asset"):
        ops.fetch_release("a/b", r"WinterBreak")


def test_manual_file_found(isolated_home):
    d = isolated_home / "downloads" / "manual"
    d.mkdir(parents=True)
    (d / "KUAL-v2.7.zip").write_bytes(b"x")
    assert ops.manual_file("*KUAL*", "KUAL", "https://x").name == "KUAL-v2.7.zip"
    assert ops.manual_file("*MRPI*", "MRPI", "https://x") is None


# ------------------------------------------------------------ jailbreak flow
@pytest.fixture
def recorded(monkeypatch):
    calls = []
    monkeypatch.setattr(ops, "backup", lambda t: calls.append("backup"))
    monkeypatch.setattr(ops, "fetch_release", lambda repo, pat: calls.append(f"fetch {repo}") or "arc")
    monkeypatch.setattr(ops, "stage_archive", lambda t, a, subdir="": calls.append("stage") or ["x"])
    return calls


def test_languagebreak_backs_up_before_staging(kindle, recorded):
    ops.jailbreak(kindle, State(firmware="5.16.2.1.1"), "languagebreak")
    assert recorded.index("backup") < recorded.index("stage")
    assert "fetch notmarek/LanguageBreak" in recorded


def test_winterbreak_default_no_backup(kindle, recorded):
    ops.jailbreak(kindle, State(firmware="5.16.2.1.1"))
    assert "backup" not in recorded
    assert "fetch KindleModding/WinterBreak" in recorded
    assert (kindle.root / ops.OTA_BLOCKER).is_dir()  # updates blocked before anything else


def test_unsupported_method_errors_instead_of_switching(kindle, recorded):
    with pytest.raises(RuntimeError, match="languagebreak does not support"):
        ops.jailbreak(kindle, State(firmware="5.17.1"), "languagebreak")
    assert recorded == []


def test_new_firmware_points_to_guide(kindle, recorded, capsys):
    ops.jailbreak(kindle, State(firmware="5.18.2"))
    assert recorded == []
    assert "kindlemodding.org" in capsys.readouterr().out


# ------------------------------------------------------------ state
def test_state_round_trip_in_isolated_home(isolated_home):
    st = State(model="kt3", firmware="5.16.2.1.1")
    st.save()
    assert (isolated_home / "state.json").exists()
    assert device.home() == isolated_home
    assert State.load().model == "kt3"


def test_state_ignores_unknown_keys(isolated_home):
    isolated_home.mkdir(parents=True)
    (isolated_home / "state.json").write_text(json.dumps({"model": "pw5", "future_key": 1}))
    assert State.load().model == "pw5"


def test_setup_places_kual_in_mrpackages(kindle, isolated_home, monkeypatch, tmp_path):
    man = isolated_home / "downloads" / "manual"
    man.mkdir(parents=True)
    with zipfile.ZipFile(man / "MRPI-20230101.zip", "w") as z:
        z.writestr("extensions/MRInstaller/config.xml", "<x/>")
        z.writestr("mrpackages/.keep", "")
    with zipfile.ZipFile(man / "KUAL-coplate.zip", "w") as z:
        z.writestr("KUAL/Update_KUALBooklet_v2.0_install.bin", "bin")
    hot = tmp_path / "Update_hotfix_universal.bin"
    hot.write_bytes(b"h")
    monkeypatch.setattr(ops, "fetch_release", lambda repo, pat: hot)
    ops.setup(kindle, State(firmware="5.16.2.1.1"), with_koreader=False)
    r = kindle.root
    assert (r / "extensions/MRInstaller/config.xml").exists()
    assert (r / "mrpackages/Update_KUALBooklet_v2.0_install.bin").exists()
    assert (r / "Update_hotfix_universal.bin").exists()
    # the hotfix guide: no OTA blocker while "Update Your Kindle" installs it
    assert not (r / ops.OTA_BLOCKER).exists()


def test_setup_after_winterbreak_skips_hotfix_and_blocks(kindle, isolated_home, monkeypatch):
    _peki_and_mrpi(isolated_home / "downloads" / "manual")
    (kindle.root / "Update_hotfix_universal.bin").write_bytes(b"old")
    monkeypatch.setattr(ops, "fetch_release", lambda *a: pytest.fail("no download needed"))
    st = State(firmware="5.16.2.1.1", history=["jailbroken with winterbreak (guided)"])
    ops.setup(kindle, st, with_koreader=False)
    r = kindle.root
    assert not (r / "Update_hotfix_universal.bin").exists()
    assert (r / ops.OTA_BLOCKER).is_dir()
    assert (r / "documents/KUAL.jar").exists()
    assert (r / "extensions/cleanyourkindle/bin/sleep.sh").exists()


def _peki_and_mrpi(man):
    man.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(man / "kual-mrinstaller-khf.zip", "w") as z:
        z.writestr("ChangeLog.txt", "x")
        z.writestr("VERSION", "1")
        z.writestr("extensions/MRInstaller/config.xml", "<x/>")
        z.writestr("mrpackages/", "")
    with zipfile.ZipFile(man / "PEKI.zip", "w") as z:
        z.writestr("KUAL.jar", "j")
        z.writestr("KUAL.sh", "s")


def test_kual_mrpi_peki_layout(kindle, isolated_home):
    _peki_and_mrpi(isolated_home / "downloads" / "manual")
    ops.install_kual_mrpi(kindle)
    r = kindle.root
    assert (r / "extensions/MRInstaller/config.xml").exists()
    assert (r / "mrpackages").is_dir()
    assert (r / "documents/KUAL.jar").exists() and (r / "documents/KUAL.sh").exists()
    assert not (r / "ChangeLog.txt").exists() and not (r / "VERSION").exists()


def test_mrinstaller_is_never_taken_for_kual(kindle, isolated_home, monkeypatch, tmp_path):
    man = isolated_home / "downloads" / "manual"
    _peki_and_mrpi(man)
    (man / "PEKI.zip").unlink()
    peki = tmp_path / "PEKI.zip"
    with zipfile.ZipFile(peki, "w") as z:
        z.writestr("KUAL.jar", "j")
        z.writestr("KUAL.sh", "s")
    urls = []
    monkeypatch.setattr(ops, "fetch_url", lambda url, name: urls.append(url) or peki)
    ops.install_kual_mrpi(kindle)
    assert urls == [ops.PEKI_URL]
    assert (kindle.root / "documents/KUAL.jar").exists()


def test_kual_mrpi_downloaded_when_not_in_manual(kindle, isolated_home, monkeypatch, tmp_path):
    src = tmp_path / "src"
    _peki_and_mrpi(src)
    got = []
    monkeypatch.setattr(ops, "fetch_url", lambda url, name: got.append(name) or src / name)
    ops.install_kual_mrpi(kindle)
    assert got == ["kual-mrinstaller-khf.zip", "PEKI.zip"]


def test_boot_into_over_usb(kindle, capsys):
    ops.install_extras(kindle)
    (kindle.root / ops.BOOT_FLAG).touch()
    ops.boot_into(kindle, "amazon")
    assert not (kindle.root / ops.BOOT_FLAG).exists()
    ops.boot_into(kindle, "koreader")          # needs root on the Kindle: only instructions
    assert "Open KOReader when the Kindle starts" in capsys.readouterr().out
    assert (kindle.root / "extensions/cleanyourkindle/upstart/cleanyourkindle-boot.conf").exists()
    assert (kindle.root / "extensions/cleanyourkindle/bin/bootctl.sh").exists()


def test_restore_makes_boot_trigger_inert(kindle):
    ops.install_extras(kindle)
    (kindle.root / ops.BOOT_FLAG).touch()
    ops.restore(kindle, State())
    assert not (kindle.root / ops.BOOT_FLAG).exists()
