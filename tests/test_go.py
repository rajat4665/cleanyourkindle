import os
import subprocess
import time

import pytest

from cleanyourkindle import freebooks, go, guided, ops, wallpapers
from cleanyourkindle.device import State
from tests.conftest import make_epub

ROOT = ops.REPO_ROOT


@pytest.fixture
def fake_world(kindle, monkeypatch, tmp_path):
    """A jailbroken USB Kindle; no network, no real eject."""
    (kindle.root / "documents/JAILBROKEN.txt").write_text("You are jailbroken!")
    calls = []
    monkeypatch.setattr("cleanyourkindle.device.connect", lambda st, via="auto": kindle)
    monkeypatch.setattr(ops, "setup", lambda t, st, with_koreader=True: (calls.append("setup"), ops.install_extras(t)))
    monkeypatch.setattr(ops, "backup", lambda t: calls.append("backup"))
    monkeypatch.setattr(guided, "eject", lambda root: calls.append("eject") or True)

    def fake_walls(t, sources, model, search=None, count=10, out_dir=None, set_sleep=True):
        calls.append(f"walls:{search}")
        t.put(ROOT / "docs" / "dashboard.png", f"{wallpapers.DEVICE_DIR}/wp-{search or 'own'}.png")
        return []
    monkeypatch.setattr(wallpapers, "add", fake_walls)
    monkeypatch.setattr(freebooks, "add", lambda t, q, n: (calls.append("free"),
                                                          t.put(ROOT / "LICENSE", f"{freebooks.FOLDER}/x.epub")))
    inbox = tmp_path / "inbox"
    return kindle, calls, inbox


def test_first_run_does_everything_and_stages_first_boot(fake_world, capsys):
    kindle, calls, inbox = fake_world
    make_epub(inbox / "Books" / "mine.epub")
    st = State(model="kt3", firmware="5.16.2.1.1")
    go.run(st, inbox=inbox)
    r = kindle.root
    assert calls[:2] == ["backup", "setup"] and calls[-1] == "eject"
    assert (r / "documents/books/mine.epub").exists()
    assert "walls:studio ghibli" in calls and "free" in calls
    # Lock-screen slides are the default sleep screen, with a slides.toml to edit in the inbox
    assert (r / wallpapers.SLEEP_FILE).read_text().strip() == "slides"
    assert (inbox / "slides.toml").exists()
    assert any(n.endswith("-today.png") for n in kindle.listdir("cleanyourkindle/slides"))
    em = (r / "emergency.sh").read_text()
    assert go.EMERGENCY_MARK in em and "rm -f /mnt/us/emergency.sh" in em
    assert "tap 'CleanYourKindle Setup'" in capsys.readouterr().out
    assert (r / go.TAP_LAUNCHER).exists()
    assert (inbox / "Manga").is_dir() and (inbox / "README.txt").exists()


def test_second_run_adds_only_new_things(fake_world, capsys):
    kindle, calls, inbox = fake_world
    make_epub(inbox / "Books" / "mine.epub")
    st = State(model="kt3", firmware="5.16.2.1.1")
    go.run(st, inbox=inbox)
    (kindle.root / "emergency.sh").unlink()          # the Kindle ran it at boot...
    (kindle.root / ops.BOOT_FLAG).touch()            # ...and switched start-up on
    calls.clear()
    capsys.readouterr()
    go.run(st, inbox=inbox)
    out = capsys.readouterr().out
    assert "added documents/books/mine.epub" not in out
    assert not any(c.startswith("walls:") and c != "walls:None" for c in calls) and "free" not in calls
    assert not (kindle.root / "emergency.sh").exists() and "already on" in out


def test_unrun_emergency_script_falls_back_to_library_tap(fake_world, capsys):
    kindle, calls, inbox = fake_world
    st = State(model="kt3", firmware="5.16.2.1.1")
    go.run(st, inbox=inbox)
    (kindle.root / go.TAP_LAUNCHER).unlink()
    capsys.readouterr()
    go.run(st, inbox=inbox)                          # restart happened, but nothing ran it
    assert "didn't run" in capsys.readouterr().out
    assert (kindle.root / go.TAP_LAUNCHER).exists() and (kindle.root / "emergency.sh").exists()


def test_foreign_emergency_script_is_left_alone(fake_world, capsys):
    kindle, calls, inbox = fake_world
    (kindle.root / "emergency.sh").write_text("#!/bin/sh\necho someone else's\n")
    go.run(State(model="kt3", firmware="5.16.2.1.1"), inbox=inbox)
    assert "someone else's" in (kindle.root / "emergency.sh").read_text()
    assert "isn't ours" in capsys.readouterr().out


def test_not_jailbroken_stops_early(fake_world):
    kindle, calls, inbox = fake_world
    (kindle.root / "documents/JAILBROKEN.txt").unlink()
    with pytest.raises(RuntimeError, match="not jailbroken"):
        go.run(State(model="kt3", firmware="5.16.2.1.1"), inbox=inbox)
    assert "setup" not in calls


def test_boot_off_by_choice(fake_world):
    kindle, calls, inbox = fake_world
    go.run(State(model="kt3", firmware="5.16.2.1.1", boot_koreader=False), inbox=inbox)
    assert not (kindle.root / "emergency.sh").exists()


# ------------------------------------------------------------ on-device scripts
BIN = ROOT / "kual" / "cleanyourkindle" / "bin"


def test_handoff_waits_for_unplug_then_restarts_koreader(tmp_path):
    mounts = tmp_path / "mounts"
    mounts.write_text("/dev/loop0 /mnt/us vfat rw 0 0\n")
    ko = tmp_path / "koreader.sh"
    ko.write_text(f'touch "{tmp_path}/restarted"\n')
    env = {**os.environ, "CKY_MOUNTS": str(mounts), "CKY_KOREADER": str(ko), "CKY_POLL": "0.1",
           "CKY_SETTLE": "0"}
    p = subprocess.Popen(["sh", str(BIN / "usb-handoff.sh")], env=env)
    time.sleep(0.5)
    mounts.write_text("")                    # the computer took the drive
    time.sleep(0.5)
    assert p.poll() is None and not (tmp_path / "restarted").exists()
    mounts.write_text("/dev/loop0 /mnt/us vfat rw 0 0\n")   # ejected + unplugged
    p.wait(timeout=10)
    assert (tmp_path / "restarted").exists()


def test_boot_runs_once_per_boot(tmp_path):
    d = tmp_path / "cky"
    d.mkdir()
    (d / "boot-koreader").touch()
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "lipc-wait-event").write_text("#!/bin/sh\nexit 0\n")
    (fake / "lipc-wait-event").chmod(0o755)
    ko = tmp_path / "ko.sh"
    ko.write_text(f'echo x >> "{tmp_path}/runs"\n')
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "CKY_DIR": str(d),
           "CKY_KOREADER": str(ko), "CKY_LOCK": str(tmp_path / "lock")}
    for _ in range(2):                       # trigger + first-time emergency.sh in one boot
        subprocess.run(["sh", str(BIN / "boot.sh")], env=env, check=True, timeout=10)
    assert (tmp_path / "runs").read_text().count("x") == 1


def test_emergency_script_deletes_itself_and_never_loops():
    s = (BIN / "emergency.sh").read_text()
    assert go.EMERGENCY_MARK in s
    assert "rm -f /mnt/us/emergency.sh" in s
    assert s.index("rm -f /mnt/us/emergency.sh") < s.index("cyk-boot.sh"), "delete before launching anything"
