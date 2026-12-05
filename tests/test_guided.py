import pytest

from cleanyourkindle import guided, ops
from cleanyourkindle.device import USB, State


@pytest.fixture
def staged(monkeypatch):
    calls = []

    def fake_jailbreak(t, state, key, show_steps=True):
        calls.append(key)
        (t.root / "mesquito").mkdir()
        (t.root / "._mesquito").write_bytes(b"x")

    monkeypatch.setattr(ops, "jailbreak", fake_jailbreak)
    return calls


def plug_sequence(root, *states):
    """find_usb() answers: True -> mounted at root, False -> unplugged."""
    seq = list(states)
    return lambda: (root if (seq.pop(0) if len(seq) > 1 else seq[0]) else None)


def test_full_guided_flow(kindle, staged):
    (kindle.root / "update_kindle_5.17.bin").write_bytes(b"ota")
    (kindle.root / "Update_hotfix_universal.bin").write_bytes(b"keep")
    setups = []
    st = State(model="kt3", firmware="5.16.2.1.1")
    guided.run(kindle, st, confirm=lambda q: True, do_eject=lambda r: True,
               find_usb=plug_sequence(kindle.root, False, True), sleep=lambda s: None,
               do_setup=lambda t, s, with_koreader: setups.append((t.root, with_koreader)))
    assert staged == ["winterbreak"]
    assert not (kindle.root / "._mesquito").exists()
    assert not (kindle.root / "update_kindle_5.17.bin").exists()
    assert (kindle.root / "Update_hotfix_universal.bin").exists()
    assert setups == [(kindle.root, True)]
    assert st.jailbroken and "winterbreak" in st.history[-1]


def test_waits_through_unplug_and_replug(kindle, staged):
    # still mounted twice (user slow to unplug), gone twice, then back
    find = plug_sequence(kindle.root, True, True, False, False, True)
    guided.run(kindle, State(firmware="5.16.2.1.1"), confirm=lambda q: True, do_eject=lambda r: False,
               find_usb=find, sleep=lambda s: None, do_setup=lambda *a, **k: None)


def test_user_says_it_did_not_run(kindle, staged):
    st = State(firmware="5.16.2.1.1")
    ran = []
    with pytest.raises(RuntimeError, match="troubleshooting"):
        guided.run(kindle, st, confirm=lambda q: False, do_eject=lambda r: True,
                   find_usb=plug_sequence(kindle.root, False, True), sleep=lambda s: None,
                   do_setup=lambda *a, **k: ran.append(1))
    assert not ran and not st.jailbroken


def test_needs_usb():
    with pytest.raises(RuntimeError, match="USB"):
        guided.run(object(), State(firmware="5.16.2.1.1"))


def test_no_guided_method_for_new_firmware(kindle):
    with pytest.raises(RuntimeError, match="No guided jailbreak"):
        guided.run(kindle, State(firmware="5.18.1"))


def test_wait_for_times_out():
    now = [0.0]

    def sleep(s):
        now[0] += s

    with pytest.raises(RuntimeError, match="timed out"):
        guided.wait_for(lambda: None, timeout=10, poll=3, sleep=sleep, clock=lambda: now[0])


def test_clean_macos_metadata(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "._x").write_bytes(b"")
    (tmp_path / "._y").write_bytes(b"")
    (tmp_path / "keep.epub").write_bytes(b"")
    assert guided.clean_macos_metadata(tmp_path) == 2
    assert (tmp_path / "keep.epub").exists()


def test_cli_flag_parses(monkeypatch):
    from cleanyourkindle import cli
    seen = {}
    monkeypatch.setattr(cli, "cmd_jailbreak", lambda a, st: seen.update(vars(a)))
    # re-bind: main() captures cmd_jailbreak at parser build time via set_defaults
    cli.main(["jailbreak", "--guided", "--no-koreader"])
    assert seen["guided"] and seen["no_koreader"]
