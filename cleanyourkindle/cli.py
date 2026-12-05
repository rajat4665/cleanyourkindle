"""ckindle: jailbreak, customise and fill your Kindle, over USB or Wi-Fi."""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import firmware as fwm
from .device import SSH, State, connect, usb_root, usb_seen_as_mtp


def cmd_detect(a, st: State):
    if a.model:
        st.model = a.model
    if a.firmware:
        fwm.parse(a.firmware)
        st.firmware = a.firmware
    root = usb_root()
    print(f"USB mount : {root or ('seen but MTP-only (use OpenMTP or Wi-Fi)' if usb_seen_as_mtp() else 'none')}")
    if st.host:
        try:
            fw = SSH(st.host, st.port).firmware()
            print(f"Wi-Fi/SSH : root@{st.host}:{st.port} -> {fw}")
            st.firmware = ".".join(map(str, fwm.parse(fw)))
            st.jailbroken = True
        except Exception as e:  # noqa: BLE001
            print(f"Wi-Fi/SSH : {st.host}:{st.port} unreachable ({e})")
    st.save()
    print(f"Model     : {st.model}  ({'x'.join(map(str, fwm.MODELS[st.model][:2]))} px)")
    print(f"Firmware  : {st.firmware or 'unknown: pass --firmware (Settings > Device Options > Device Info)'}")
    if st.firmware:
        ms = fwm.methods_for(st.firmware)
        print(f"Jailbreak : {', '.join(m.name for m in ms) or 'none known'}  (best first)")
        print(f"KOReader  : {fwm.koreader_flavour(st.firmware)} build")
        print("Keep the Kindle in Airplane mode until updates are blocked, or Amazon may update it.")


def cmd_connect(a, st: State):
    st.host, st.port = a.host, a.port
    fw = SSH(a.host, a.port).firmware()
    st.firmware = ".".join(map(str, fwm.parse(fw)))
    st.jailbroken = True
    st.save()
    print(f"Connected to root@{a.host}:{a.port}, firmware {fw}. Saved for next time.")


def cmd_doctor(a, st: State):
    from . import ops
    t = connect(st, a.via)
    print(f"Transport : {t.name}")
    print(f"OTA block : {'yes' if t.exists(ops.OTA_BLOCKER) else 'NO (run `ckindle block-updates`)'}")
    kual = t.exists("documents/KUAL.jar") or t.exists("extensions/kual")
    print(f"{'KUAL':<22}: {'ok' if kual else 'missing'}")
    for rel, what in (("extensions/MRInstaller", "MRPI"),
                      ("koreader", "KOReader"), ("extensions/cleanyourkindle", "CleanYourKindle menu"),
                      ("cleanyourkindle/dashboard.png", "Dashboard image")):
        print(f"{what:<22}: {'ok' if t.exists(rel) else 'missing'}")
    print("Sources   : https://kindlemodding.org  ·  https://github.com/koreader/koreader")


def cmd_status(a, st: State):
    from . import checklist
    try:
        t = connect(st, a.via)
    except RuntimeError:
        t = None
    checklist.show(t, st)


def cmd_wallpapers(a, st: State):
    from . import wallpapers
    t = None if a.preview else connect(st, a.via)
    wallpapers.add(t, a.sources, st.model, search=a.search, count=a.count)


def cmd_sleep(a, st: State):
    from . import wallpapers
    wallpapers.set_sleep_screen(connect(st, a.via), a.mode)
    print(f"Sleep screen set to {a.mode}. It applies the next time KOReader starts.")


def cmd_boot(a, st: State):
    from . import ops
    st.boot_koreader = a.target == "koreader"
    st.save()
    ops.boot_into(connect(st, a.via), a.target)


def cmd_go(a, st: State):
    from . import go
    go.run(st, a.via, Path(a.inbox).expanduser() if a.inbox else None)


def cmd_freebooks(a, st: State):
    from . import freebooks
    t = None if a.dry_run else connect(st, a.via)
    freebooks.add(t, a.query, a.count, a.language, dry_run=a.dry_run)


def cmd_backup(a, st):
    from . import ops
    ops.backup(connect(st, a.via))


def cmd_block(a, st):
    from . import ops
    ops.block_ota(connect(st, a.via), st)


def cmd_unblock(a, st):
    from . import ops
    ops.unblock_ota(connect(st, a.via), st)


def cmd_jailbreak(a, st: State):
    from . import ops
    if not st.firmware:
        sys.exit("Firmware unknown. Run: ckindle detect --firmware 5.x.y.z")
    if a.dry_run:
        for m in fwm.methods_for(st.firmware):
            print(f"- {m.name}: {m.note}\n  {m.guide}")
        return
    if a.guided:
        from . import guided
        guided.run(connect(st, "usb"), st, a.method, with_koreader=not a.no_koreader)
        return
    ops.jailbreak(connect(st, a.via), st, a.method)


def cmd_setup(a, st):
    from . import ops
    ops.setup(connect(st, a.via), st, with_koreader=not a.no_koreader)


def cmd_extras(a, st):
    from . import ops
    ops.install_extras(connect(st, a.via))


def cmd_add(a, st):
    from . import books
    t = None if a.dry_run else connect(st, a.via)
    books.add(t, [Path(p) for p in a.paths], st.model, manga=not a.ltr, stock=a.stock,
              collection=a.into, dry_run=a.dry_run)


def cmd_dashboard(a, st: State):
    from . import books, dashboard
    cfg = dashboard.load_config(a.config)
    t = None
    stats, lib = None, None
    if not a.preview:
        t = connect(st, a.via)
        tmp = Path(tempfile.mkdtemp())
        if t.get("koreader/settings/statistics.sqlite3", tmp / "stats.sqlite3"):
            stats = tmp / "stats.sqlite3"
        lib = books.library(t)
    img = dashboard.render(cfg, st.model, stats_db=stats, library=lib)
    out = Path(a.out) if a.out else (dashboard.REPO_ROOT / "dashboard" / "preview.png")
    img.save(out)
    print(f"Rendered {img.width}x{img.height} -> {out}")
    if t:
        t.put(out, "cleanyourkindle/dashboard.png")
        print("Sent to the Kindle. KUAL > CleanYourKindle > Show dashboard, or lock the Kindle in KOReader.")
        if t.name == "ssh":
            try:
                t.shell("/mnt/us/extensions/cleanyourkindle/bin/show.sh >/dev/null 2>&1 &")
            except RuntimeError:
                pass


def cmd_slides(a, st: State):
    from . import slides
    t = None if a.preview else connect(st, a.via)
    files = slides.run(t, st.model, config=a.config, out_dir=Path(a.out) if a.out else None)
    sheet = files[0].parent / "preview-sheet.png"
    slides.preview_sheet(files).save(sheet)
    print(f"  preview: {sheet}")
    if a.open and sys.platform == "darwin":
        import subprocess
        subprocess.run(["open", str(sheet)], check=False)


def cmd_benchmark(a, st: State):
    from . import benchmark as bm
    if a.compare is not None:
        paths = a.compare or [str(p) for p in bm.latest(2)]
        if len(paths) != 2:
            sys.exit("need two benchmarks: run `ckindle benchmark` before and after a change")
        print(bm.format_compare(bm.load(paths[0]), bm.load(paths[1])))
        return
    t = connect(st, "ssh")
    print(f"Sampling the Kindle for {a.seconds} s. Leave it alone (don't touch the screen)…")
    r, path = bm.run(t, a.seconds, a.label or "")
    print(bm.format_report(r))
    print(f"\nSaved {path}")


def cmd_restore(a, st):
    from . import ops
    ops.restore(connect(st, a.via), st)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ckindle", description=__doc__)
    p.add_argument("--via", choices=["auto", "usb", "ssh"], default="auto", help="how to reach the Kindle")
    p.add_argument("--inbox", help="folder to sync from (default ~/Kindle)")
    p.set_defaults(fn=cmd_go)   # plain `./ckindle`: do everything
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("detect", help="find the Kindle, record model + firmware, pick a jailbreak")
    s.add_argument("--model", choices=sorted(fwm.MODELS))
    s.add_argument("--firmware", help="e.g. 5.16.2.1.1")
    s.set_defaults(fn=cmd_detect)

    s = sub.add_parser("connect", help="use Wi-Fi (SSH) from now on")
    s.add_argument("host")
    s.add_argument("--port", type=int, default=2222, help="2222 = KOReader SSH, 22 = USBNetLite")
    s.set_defaults(fn=cmd_connect)

    sub.add_parser("go", help="do everything (same as plain ./ckindle)").set_defaults(fn=cmd_go)
    sub.add_parser("status", help="checklist: what is done, and what to do next").set_defaults(fn=cmd_status)
    sub.add_parser("doctor", help="check what is installed").set_defaults(fn=cmd_doctor)

    s = sub.add_parser("wallpapers", help="anime/manga wallpapers for the sleep screen")
    s.add_argument("sources", nargs="*", help="image files, folders or links")
    s.add_argument("--search", help='find anime wallpapers on Wallhaven (SFW only), e.g. "one piece"')
    s.add_argument("--count", type=int, default=10, help="how many to fetch with --search")
    s.add_argument("--preview", action="store_true", help="only convert, into ~/.cleanyourkindle/wallpapers")
    s.set_defaults(fn=cmd_wallpapers)

    s = sub.add_parser("sleep", help="what the sleep screen shows")
    s.add_argument("mode", choices=["slides", "wallpapers", "dashboard"])
    s.set_defaults(fn=cmd_sleep)

    s = sub.add_parser("boot", help="what the Kindle opens when it starts")
    s.add_argument("target", choices=["koreader", "amazon"])
    s.set_defaults(fn=cmd_boot)

    s = sub.add_parser("free-books", help="free public-domain ebooks from Project Gutenberg")
    s.add_argument("query", nargs="?", help="title or author; empty = most popular")
    s.add_argument("--count", type=int, default=10)
    s.add_argument("--language", default="en", help="two-letter code, e.g. en, hi, fr")
    s.add_argument("--dry-run", action="store_true", help="only list what would be added")
    s.set_defaults(fn=cmd_freebooks)
    sub.add_parser("backup", help="copy books + settings to ~/.cleanyourkindle/backup").set_defaults(fn=cmd_backup)
    sub.add_parser("block-updates", help="stop Amazon OTA updates (keeps the jailbreak)").set_defaults(fn=cmd_block)
    sub.add_parser("allow-updates", help="undo block-updates").set_defaults(fn=cmd_unblock)

    s = sub.add_parser("jailbreak", help="stage the right jailbreak for your firmware")
    s.add_argument("--method", choices=["winterbreak", "languagebreak"])
    s.add_argument("--dry-run", action="store_true", help="only show the options")
    s.add_argument("--guided", action="store_true",
                   help="stage, eject, wait for the Kindle to come back, then run setup")
    s.add_argument("--no-koreader", action="store_true", help="with --guided: skip KOReader in setup")
    s.set_defaults(fn=cmd_jailbreak)

    s = sub.add_parser("setup", help="after jailbreak: hotfix, KUAL, MRPI, KOReader, dashboard menu")
    s.add_argument("--no-koreader", action="store_true")
    s.set_defaults(fn=cmd_setup)
    sub.add_parser("install-extras", help="(re)install only our KUAL menu + KOReader UI patch").set_defaults(fn=cmd_extras)

    s = sub.add_parser("add", help="add books, comics or manga (files or folders)")
    s.add_argument("paths", nargs="+")
    s.add_argument("--ltr", action="store_true", help="comics read left-to-right (default: manga RTL)")
    s.add_argument("--stock", action="store_true", help="convert for the stock reader instead of KOReader")
    s.add_argument("--into", help="folder under documents/ (default books/manga/comics)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("dashboard", help="render the dashboard and send it to the Kindle")
    s.add_argument("--config", help="layout file (default dashboard/dashboard.toml)")
    s.add_argument("--preview", action="store_true", help="render locally only")
    s.add_argument("--out", help="where to save the PNG")
    s.set_defaults(fn=cmd_dashboard)

    s = sub.add_parser("slides", help="lock-screen slides: the next one shows each time the Kindle sleeps")
    s.add_argument("--config", help="slides file (default ~/Kindle/slides.toml)")
    s.add_argument("--preview", action="store_true", help="draw on the computer only")
    s.add_argument("--out", help="folder for the PNGs (default ~/.cleanyourkindle/slides)")
    s.add_argument("--open", action="store_true", help="open the preview sheet when done")
    s.set_defaults(fn=cmd_slides)

    s = sub.add_parser("benchmark", help="measure CPU, memory, services and battery draw (read-only, Wi-Fi)")
    s.add_argument("--seconds", type=int, default=30, help="idle sampling time (default 30)")
    s.add_argument("--label", help="name this run, e.g. before / after-framework-stop")
    s.add_argument("--compare", nargs="*", metavar="RUN",
                   help="compare two saved runs (files or labels; default: the last two)")
    s.set_defaults(fn=cmd_benchmark)

    sub.add_parser("restore", help="remove what this tool added and re-allow updates").set_defaults(fn=cmd_restore)

    a = p.parse_args(argv)
    st = State.load()
    try:
        a.fn(a, st)
    except KeyboardInterrupt:
        sys.exit("\nstopped.")
    except RuntimeError as e:
        sys.exit(f"error: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
