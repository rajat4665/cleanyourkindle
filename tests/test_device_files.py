"""Checks for files that run on the Kindle, so typos are caught before they reach the device."""
import json
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KUAL = ROOT / "kual" / "cleanyourkindle"
SCRIPTS = sorted((KUAL / "bin").glob("*.sh"))
LUA = sorted((ROOT / "koreader" / "patches").glob("*.lua"))


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_shell_scripts_parse_and_are_executable(script):
    subprocess.run(["sh", "-n", str(script)], check=True)
    assert os.access(script, os.X_OK), f"{script.name} is not executable"
    assert script.read_text().startswith("#!/bin/sh"), "Kindle has busybox sh, not bash"
    assert "\r" not in script.read_text(), "CRLF line endings break busybox"


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_shellcheck():
    subprocess.run(["shellcheck", "-s", "sh", *map(str, SCRIPTS)], check=True)


def test_menu_json_actions_exist():
    menu = json.loads((KUAL / "menu.json").read_text())
    items = menu["items"][0]["items"]
    assert items, "empty KUAL menu"
    for it in items:
        assert {"name", "action"} <= it.keys()
        action = it["action"]
        if not action.startswith("/"):
            assert (KUAL / action).exists(), f"menu action missing: {action}"


def test_config_xml_points_to_menu():
    root = ET.parse(KUAL / "config.xml").getroot()
    assert root.findtext("information/id") == "cleanyourkindle"
    assert root.find("menus/menu").text == "menu.json"


@pytest.mark.parametrize("lua", LUA, ids=lambda p: p.name)
def test_koreader_patch(lua):
    src = lua.read_text()
    assert lua.name[0].isdigit(), "KOReader only loads patches named <priority>-<name>.lua"
    for k in ("start_with", "screensaver_type", "filemanager_display_mode"):
        assert k in src
    checker = shutil.which("luac") or shutil.which("luajit")
    if checker:
        args = [checker, "-p", str(lua)] if "luac" in checker else [checker, "-bl", str(lua)]
        subprocess.run(args, check=True, capture_output=True)
    else:  # crude balance check when no Lua is installed
        opens = src.count(" then") - src.count("elseif ") + src.count(" do\n") + src.count("function")
        assert opens == src.count("end") - src.count("endswith"), "unbalanced blocks"


ALL_LUA = sorted((ROOT / "koreader").rglob("*.lua"))


@pytest.mark.parametrize("lua", ALL_LUA, ids=lambda p: p.name if p.parent.name == "patches" else f"{p.parent.name}/{p.name}")
def test_lua_parses(lua):
    luaparser = pytest.importorskip("luaparser.ast")
    luaparser.parse(lua.read_text())


def test_koreader_plugin_layout():
    plug = ROOT / "koreader" / "plugins" / "cleanyourkindle.koplugin"
    meta, main = (plug / "_meta.lua").read_text(), (plug / "main.lua").read_text()
    assert 'name = "cleanyourkindle"' in meta and 'name = "cleanyourkindle"' in main
    assert "registerToMainMenu" in main and "addToMainMenu" in main
    # must agree with the Python side and the start-up patch
    from cleanyourkindle import wallpapers
    patch = (ROOT / "koreader" / "patches" / "2-cleanyourkindle-ui.lua").read_text()
    assert f'"/mnt/us/{wallpapers.DEVICE_DIR}"' in patch
    assert f'"/mnt/us/{wallpapers.SLEEP_FILE}"' in patch
    base, wall, sleep = (x.rsplit("/", 1) for x in (wallpapers.DEVICE_DIR, wallpapers.DEVICE_DIR, wallpapers.SLEEP_FILE))
    assert f'BASE = "/mnt/us/{base[0]}"' in main
    assert f'BASE .. "/{wall[1]}"' in main and f'BASE .. "/{sleep[1]}"' in main
    assert '"cleanyourkindle_sleep_applied"' in main and '"cleanyourkindle_sleep_applied"' in patch


def _boot(tmp_path, runs_for: int):
    """Run boot.sh with a fake KOReader that stays open `runs_for` seconds (date is faked)."""
    d, fake = tmp_path / "cky", tmp_path / "bin"
    d.mkdir(exist_ok=True)
    fake.mkdir(exist_ok=True)
    (fake / "lipc-wait-event").write_text("#!/bin/sh\nexit 0\n")
    # `date +%s` returns 1000 before KOReader runs and 1000+runs_for after it.
    (fake / "date").write_text(f'#!/bin/sh\nif [ -f "{d}/ran" ]; then echo $((1000+{runs_for})); else echo 1000; fi\n')
    ko = tmp_path / "koreader.sh"
    ko.write_text(f'touch "{d}/ran"\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "CKY_DIR": str(d), "CKY_KOREADER": str(ko),
           "CKY_LOCK": str(tmp_path / f"lock{len(list(tmp_path.glob('lock*')))}")}
    (d / "ran").unlink(missing_ok=True)
    subprocess.run(["sh", str(KUAL / "bin" / "boot.sh")], env=env, check=True, timeout=10)
    return d


def test_boot_is_off_without_flag(tmp_path):
    d = _boot(tmp_path, 100)
    assert not (d / "ran").exists()


def test_boot_crash_guard_turns_autostart_off(tmp_path):
    d = tmp_path / "cky"
    d.mkdir()
    (d / "boot-koreader").touch()
    for _ in range(3):                      # KOReader "crashes" within 2 s, three boots running
        _boot(tmp_path, 2)
        assert (d / "ran").exists()
    _boot(tmp_path, 2)                      # 4th boot: guard trips, KOReader not started
    assert not (d / "ran").exists()
    assert not (d / "boot-koreader").exists()


def test_boot_normal_use_resets_counter(tmp_path):
    d = tmp_path / "cky"
    d.mkdir()
    (d / "boot-koreader").touch()
    (d / "boot-fails").write_text("2\n")
    _boot(tmp_path, 600)                    # used for 10 minutes
    assert (d / "boot-fails").read_text().strip() == "0"
    assert (d / "boot-koreader").exists()


def test_upstart_trigger_is_minimal_and_safe():
    conf = (KUAL / "upstart" / "cleanyourkindle-boot.conf").read_text()
    assert "\r" not in conf
    assert "respawn" not in conf.split("#")[-1] and "\nrespawn" not in conf, "must never respawn (boot loop)"
    assert "\ntask\n" in conf and "/mnt/us/STOCK" in conf
    assert "start on framework_ready and started lab126_gui and started kppmainapp" in conf
