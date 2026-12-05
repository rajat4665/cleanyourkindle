import subprocess

import pytest

from cleanyourkindle import benchmark as bm, cli


def probe_output(t, uptime, cpu_idle, cvm_ticks, ko_ticks, extra_proc=True, current="@gasgauge -85"):
    procs = [
        f"@proc 98000|812 (cvm) S 1 812 812 0 -1 4194560 1 0 0 0 {cvm_ticks} 0 0 0 20 0 30 0 99 1|/usr/java/bin/cvm -Xmx50m",
        f"@proc 41000|1500 (reader.lua) S 1 1500 1 0 -1 0 0 0 0 0 {ko_ticks} 0 0 0 20 0 1 0 1 1|./reader.lua",
        "@proc 0|2 (kthreadd) S 0 0 0 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 1 1|",
    ]
    if extra_proc:
        procs.append("@proc 1200|900 (weird (name) x) S 1 9 9 0 -1 0 0 0 0 0 5 5 0 0 20 0 1 0 1 1|odd")
    return "\n".join([
        f"@time {t}", f"@uptime {uptime}", "@load 0.42 0.30 0.25 1/90 1234",
        f"@cpu cpu  100 0 50 {cpu_idle} 10 0 0 0 0 0",
        "@mem MemTotal:       511000 kB", "@mem MemFree:        120000 kB",
        "@mem Buffers:         10000 kB", "@mem Cached:         100000 kB",
        *procs,
        "@job lab126_gui start/running", "@job framework start/running, process 812",
        "@job otaupd stop/waiting", "@job tmd start/running, process 700",
        "@batt 87", "@charging 0", current, "@wifi CONNECTED", "@end",
    ])


def test_parse_and_report():
    a = bm.parse(probe_output(1000, 100.0, 1000, cvm_ticks=500, ko_ticks=100))
    b = bm.parse(probe_output(1030, 130.0, 1200, cvm_ticks=560, ko_ticks=110))
    assert a.procs[812].job == "framework"
    assert a.procs[900].name == "weird (name) x"          # parentheses in the process name
    assert b.current_ma == 85
    r = bm.report(a, b, "before")
    assert r.seconds == 30.0
    top = r.procs[0]
    assert top["name"] == "cvm" and top["job"] == "framework"
    assert top["cpu_pct"] == pytest.approx(100 * 60 / 200, abs=0.1)
    assert r.mem_used_mb == pytest.approx((511000 - 120000 - 10000 - 100000) / 1024, abs=0.1)
    assert r.jobs_running == ["framework", "lab126_gui", "tmd"]
    assert r.battery == "87" and r.wifi == "CONNECTED"
    text = bm.format_report(r)
    assert "cvm (framework)" in text and "85 mA" in text


def test_sysfs_current_in_microamps():
    s = bm.parse(probe_output(1, 1, 1, 1, 1, current="@current /sys/class/power_supply/bd7181x_bat/current_now -120000"))
    assert s.current_ma == 120


def test_missing_current_is_none():
    s = bm.parse(probe_output(1, 1, 1, 1, 1, current=""))
    assert s.current_ma is None
    assert "not exposed" in bm.format_report(bm.report(s, s))


def test_pid_reuse_not_counted_as_delta():
    a = bm.parse(probe_output(1, 1, 1000, 500, 100))
    b_out = probe_output(31, 31, 1200, 500, 100).replace("(cvm)", "(newproc)")
    b = bm.parse(b_out)
    r = bm.report(a, b)
    newp = next(p for p in r.procs if p["name"] == "newproc")
    assert newp["cpu_pct"] == pytest.approx(100 * 500 / 200, abs=0.1)   # whole life counted, no negative


def test_compare_and_save_load(isolated_home):
    a = bm.report(bm.parse(probe_output(1, 1, 1000, 500, 100)),
                  bm.parse(probe_output(31, 31, 1200, 560, 110)), "before")
    b_proc = (probe_output(31, 31, 1290, 560, 110).replace("@job lab126_gui start/running\n", "")
              .replace("MemFree:        120000", "MemFree:        180000"))
    b = bm.report(bm.parse(probe_output(1, 1, 1000, 500, 100)), bm.parse(b_proc), "after")
    out = bm.format_compare(a, b)
    assert "Stopped: lab126_gui" in out
    assert "Memory used  274.4 -> 215.8 MB (-58.6)  better" in out


def test_cli_benchmark_uses_ssh_and_saves(isolated_home, monkeypatch, capsys):
    calls = iter([probe_output(1, 10, 1000, 500, 100), probe_output(31, 40, 1200, 560, 110)])

    class FakeSSH:
        name = "ssh"
        def shell(self, cmd):
            assert "initctl list" in cmd and "rm " not in cmd and "stop " not in cmd   # read-only
            return next(calls)
    monkeypatch.setattr(cli, "connect", lambda st, via: FakeSSH() if via == "ssh" else pytest.fail(via))
    monkeypatch.setattr(bm.time, "sleep", lambda s: None)
    cli.main(["benchmark", "--seconds", "1", "--label", "before"])
    saved = list((isolated_home / "benchmarks").glob("*-before.json"))
    assert len(saved) == 1
    assert bm.load("before").label == "before"
    assert "CPU busy" in capsys.readouterr().out


def test_probe_is_valid_sh():
    subprocess.run(["sh", "-n"], input=bm.PROBE, text=True, check=True)
