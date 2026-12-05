"""Measure the Kindle before changing anything: memory, CPU per process, services, battery draw.

`ckindle benchmark` samples the device twice over SSH (default 30 s apart, leave the Kindle idle)
and reports which processes use the CPU and memory, which Amazon services (upstart jobs) run,
and the battery's current draw where the Kindle exposes it. Snapshots are saved as JSON in
~/.cleanyourkindle/benchmarks/ so `ckindle benchmark --compare` can show before/after.

Read-only: it runs `cat`, `ls`, `initctl list` and battery queries, nothing else.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import device
from .device import Transport

# One shell round trip per sample. Busybox-only commands, no writes.
PROBE = r"""
echo "@time $(date +%s)"
echo "@uptime $(cut -d' ' -f1 /proc/uptime)"
echo "@load $(cat /proc/loadavg)"
echo "@cpu $(head -n1 /proc/stat)"
grep -E '^(MemTotal|MemFree|MemAvailable|Buffers|Cached|SwapTotal|SwapFree):' /proc/meminfo | sed 's/^/@mem /'
for d in /proc/[0-9]*; do
  [ -r "$d/stat" ] || continue
  st=$(cat "$d/stat" 2>/dev/null) || continue
  rss=$(grep '^VmRSS:' "$d/status" 2>/dev/null | tr -s ' ' | cut -d' ' -f2)
  cmd=$(tr '\0' ' ' < "$d/cmdline" 2>/dev/null | cut -c1-120)
  echo "@proc ${rss:-0}|$st|$cmd"
done
initctl list 2>/dev/null | sed 's/^/@job /'
echo "@batt $(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)"
echo "@charging $(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null)"
for f in /sys/class/power_supply/*/current_now /sys/devices/system/*/*/battery_current; do
  [ -r "$f" ] && echo "@current $f $(cat "$f")"
done
command -v gasgauge-info >/dev/null 2>&1 && echo "@gasgauge $(gasgauge-info -c 2>/dev/null)"
echo "@wifi $(lipc-get-prop com.lab126.wifid cmState 2>/dev/null)"
echo "@end"
"""


@dataclass
class Proc:
    pid: int
    name: str
    cmd: str
    rss_kb: int
    ticks: int          # utime + stime, in clock ticks
    job: str = ""


@dataclass
class Sample:
    time: float
    uptime: float
    load: str
    cpu_total: int
    cpu_idle: int
    mem: dict[str, int]
    procs: dict[int, Proc]
    jobs: dict[str, str]           # job -> "start/running, process 1234"
    battery: str
    charging: str
    current_ma: float | None
    wifi: str


def _parse_stat(stat: str) -> tuple[int, str, int]:
    """/proc/pid/stat -> (pid, comm, utime+stime). comm may contain spaces/parentheses."""
    pid = int(stat.split(" ", 1)[0])
    comm = stat[stat.index("(") + 1:stat.rindex(")")]
    rest = stat[stat.rindex(")") + 2:].split()
    return pid, comm, int(rest[11]) + int(rest[12])      # fields 14, 15 (utime, stime)


def parse(out: str) -> Sample:
    mem, procs, jobs = {}, {}, {}
    vals = {"time": 0.0, "uptime": 0.0, "load": "", "battery": "", "charging": "", "wifi": ""}
    cpu_total = cpu_idle = 0
    current: float | None = None
    for line in out.splitlines():
        if not line.startswith("@"):
            continue
        tag, _, rest = line[1:].partition(" ")
        rest = rest.strip()
        if tag in ("time", "uptime"):
            vals[tag] = float(rest or 0)
        elif tag == "load":
            vals["load"] = " ".join(rest.split()[:3])
        elif tag == "cpu":
            nums = [int(x) for x in rest.split()[1:]]
            cpu_total, cpu_idle = sum(nums), nums[3] + (nums[4] if len(nums) > 4 else 0)
        elif tag == "mem":
            k, v = rest.split(":", 1)
            mem[k] = int(v.split()[0])
        elif tag == "proc":
            try:
                rss, stat, cmd = rest.split("|", 2)
                pid, comm, ticks = _parse_stat(stat)
            except (ValueError, IndexError):
                continue
            procs[pid] = Proc(pid, comm, cmd.strip(), int(rss or 0), ticks)
        elif tag == "job":
            name, _, state = rest.partition(" ")
            jobs[name] = state
        elif tag == "batt":
            vals["battery"] = rest
        elif tag == "charging":
            vals["charging"] = rest
        elif tag in ("current", "gasgauge"):
            num = rest.split()[-1] if rest else ""
            try:
                v = float(num)
            except ValueError:
                continue
            # sysfs current_now is in µA; gasgauge-info -c prints mA.
            v = v / 1000 if tag == "current" and abs(v) > 5000 else v
            current = abs(v) if current is None else current
        elif tag == "wifi":
            vals["wifi"] = rest
    for name, state in jobs.items():
        if "process " in state:
            try:
                pid = int(state.rsplit("process ", 1)[1].split()[0].rstrip(","))
            except ValueError:
                continue
            if pid in procs:
                procs[pid].job = name
    return Sample(vals["time"], vals["uptime"], vals["load"], cpu_total, cpu_idle, mem, procs, jobs,
                  vals["battery"], vals["charging"], current, vals["wifi"])


def sample(t: Transport) -> Sample:
    out = t.shell(PROBE)
    if "@end" not in out:
        raise RuntimeError("the Kindle did not answer the probe completely")
    return parse(out)


@dataclass
class Report:
    when: str
    label: str
    seconds: float
    cpu_busy_pct: float
    load: str
    mem_total_mb: float
    mem_used_mb: float              # total - free - buffers - cached
    mem_available_mb: float
    battery: str
    charging: str
    current_ma: float | None
    wifi: str
    procs: list[dict] = field(default_factory=list)   # top by CPU, then by memory
    jobs_running: list[str] = field(default_factory=list)


def report(a: Sample, b: Sample, label: str = "") -> Report:
    dt_s = max(0.001, b.uptime - a.uptime)
    d_total = max(1, b.cpu_total - a.cpu_total)
    busy = 100 * (1 - (b.cpu_idle - a.cpu_idle) / d_total)
    procs = []
    for pid, p in b.procs.items():
        before = a.procs.get(pid)
        d_ticks = p.ticks - before.ticks if before and before.name == p.name else p.ticks
        procs.append({"pid": pid, "name": p.name, "job": p.job, "cmd": p.cmd[:80], "rss_mb": round(p.rss_kb / 1024, 1),
                      "cpu_pct": round(100 * d_ticks / d_total, 1)})
    procs.sort(key=lambda r: (-r["cpu_pct"], -r["rss_mb"]))
    m = b.mem
    used = m.get("MemTotal", 0) - m.get("MemFree", 0) - m.get("Buffers", 0) - m.get("Cached", 0)
    avail = m.get("MemAvailable", m.get("MemFree", 0) + m.get("Buffers", 0) + m.get("Cached", 0))
    running = sorted(j for j, s in b.jobs.items() if "start/running" in s)
    return Report(dt.datetime.now().isoformat(timespec="seconds"), label, round(dt_s, 1), round(busy, 1),
                  b.load, round(m.get("MemTotal", 0) / 1024, 1), round(used / 1024, 1), round(avail / 1024, 1),
                  b.battery, b.charging, b.current_ma, b.wifi, procs, running)


def run(t: Transport, seconds: int = 30, label: str = "") -> tuple[Report, Path]:
    a = sample(t)
    time.sleep(seconds)
    b = sample(t)
    r = report(a, b, label)
    d = device.home() / "benchmarks"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{dt.datetime.now():%Y%m%d-%H%M%S}{'-' + label if label else ''}.json"
    path.write_text(json.dumps(asdict(r), indent=2))
    return r, path


def load(path: str | Path) -> Report:
    p = Path(path)
    if not p.exists():                       # allow a label or a prefix of a saved file
        hits = sorted((device.home() / "benchmarks").glob(f"*{path}*.json"))
        if not hits:
            raise RuntimeError(f"no benchmark matching {path!r}")
        p = hits[-1]
    return Report(**json.loads(p.read_text()))


def latest(n: int = 2) -> list[Path]:
    return sorted((device.home() / "benchmarks").glob("*.json"))[-n:]


def format_report(r: Report, top: int = 12) -> str:
    cur = f"{r.current_ma:.0f} mA" if r.current_ma is not None else "not exposed by this Kindle"
    lines = [
        f"Benchmark {r.label or ''} ({r.when}, {r.seconds:.0f} s idle sample)".replace("  ", " "),
        f"  CPU busy      {r.cpu_busy_pct:5.1f} %    load {r.load}",
        f"  Memory used   {r.mem_used_mb:6.1f} MB of {r.mem_total_mb:.0f} MB   (available {r.mem_available_mb:.0f} MB)",
        f"  Battery       {r.battery or '?'} %   charging: {r.charging or '?'}   draw: {cur}",
        f"  Wi-Fi         {r.wifi or '?'}",
        f"  Services running: {len(r.jobs_running)}",
        "",
        f"  {'CPU %':>6} {'RAM MB':>7}  process (service)",
    ]
    for p in r.procs[:top]:
        lines.append(f"  {p['cpu_pct']:6.1f} {p['rss_mb']:7.1f}  {p['name']}{' (' + p['job'] + ')' if p['job'] else ''}")
    heavy = sorted(r.procs, key=lambda p: -p["rss_mb"])[:5]
    lines += ["", "  Biggest memory users: " + ", ".join(f"{p['name']} {p['rss_mb']} MB" for p in heavy)]
    return "\n".join(lines)


def format_compare(a: Report, b: Report) -> str:
    def delta(x, y, unit, better_lower=True):
        if x is None or y is None:
            return "n/a"
        d = y - x
        sign = "+" if d > 0 else ""
        good = (d < 0) == better_lower if d else None
        mark = "" if good is None else ("  better" if good else "  worse")
        return f"{x:.1f} -> {y:.1f} {unit} ({sign}{d:.1f}){mark}"
    lines = [f"Before: {a.label or a.when}   After: {b.label or b.when}",
             f"  CPU busy     {delta(a.cpu_busy_pct, b.cpu_busy_pct, '%')}",
             f"  Memory used  {delta(a.mem_used_mb, b.mem_used_mb, 'MB')}",
             f"  Available    {delta(a.mem_available_mb, b.mem_available_mb, 'MB', better_lower=False)}",
             f"  Battery draw {delta(a.current_ma, b.current_ma, 'mA')}",
             f"  Services     {len(a.jobs_running)} -> {len(b.jobs_running)}"]
    gone = sorted(set(a.jobs_running) - set(b.jobs_running))
    if gone:
        lines.append("  Stopped: " + ", ".join(gone))
    return "\n".join(lines)
