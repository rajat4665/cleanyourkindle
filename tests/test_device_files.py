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
