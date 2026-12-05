"""Talking to the Kindle: USB mass storage, or SSH over Wi-Fi once jailbroken.

USB:  older Kindles (PW4 and earlier) mount as /Volumes/Kindle on macOS.
      PW5+ use MTP, which macOS does not mount: use OpenMTP before the
      jailbreak, then switch to Wi-Fi.
Wi-Fi: KOReader's built-in SSH server (Tools > More tools > SSH server,
      port 2222) or USBNetLite (port 22). User is root.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path



def home() -> Path:
    """State, downloads and backups live here. Read per call so tests can override CKINDLE_HOME."""
    return Path(os.environ.get("CKINDLE_HOME") or Path.home() / ".cleanyourkindle")

USB_MOUNTS = [Path("/Volumes/Kindle"), Path("/media") / os.environ.get("USER", "") / "Kindle"]
DEVICE_ROOT = "/mnt/us"
MTP_MODELS = {"pw5", "pw6", "basic", "scribe"}  # macOS can't mount these (MTP); older ones are USB drives  # the USB-visible partition, as seen from the Kindle's shell


@dataclass
class State:
    model: str = "pw4"
    firmware: str = ""
    host: str = ""
    port: int = 2222
    jailbroken: bool = False
    ota_blocked: bool = False
    boot_koreader: bool = True   # open KOReader when the Kindle starts (`ckindle boot amazon` = off)
    history: list[str] = field(default_factory=list)

    @classmethod
    def load(cls) -> "State":
        f = home() / "state.json"
        if f.exists():
            data = json.loads(f.read_text())
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        return cls()

    def save(self) -> None:
        home().mkdir(parents=True, exist_ok=True)
        (home() / "state.json").write_text(json.dumps(asdict(self), indent=2))

    def log(self, line: str) -> None:
        self.history.append(line)
        self.save()


def usb_root() -> Path | None:
    for p in USB_MOUNTS:
        if (p / "documents").is_dir():
            return p
    return None


def usb_seen_as_mtp() -> bool:
    """True if macOS sees a Kindle on USB but it is not mounted (MTP device)."""
    if shutil.which("system_profiler") is None:
        return False
    try:
        out = subprocess.run(["system_profiler", "SPUSBDataType"], capture_output=True,
                             text=True, timeout=20).stdout
    except (subprocess.SubprocessError, OSError):
        return False
    return "Kindle" in out and usb_root() is None


class Transport:
    """Uniform file + shell access. `rel` paths are relative to the user partition."""

    name = "none"

    def put(self, local: Path, rel: str) -> None: ...
    def get(self, rel: str, local: Path) -> bool: ...
    def exists(self, rel: str) -> bool: ...
    def mkdir(self, rel: str) -> None: ...
    def listdir(self, rel: str) -> list[str]: ...
    def remove(self, rel: str) -> None: ...
    def shell(self, cmd: str) -> str:
        raise RuntimeError(f"{self.name} transport has no shell; connect over Wi-Fi (SSH) for this step")


class USB(Transport):
    name = "usb"

    def __init__(self, root: Path):
        self.root = root

    def _p(self, rel: str) -> Path:
        return self.root / rel.lstrip("/")

    def put(self, local, rel):
        dst = self._p(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if Path(local).is_dir():
            shutil.copytree(local, dst, dirs_exist_ok=True, copy_function=shutil.copy)
            twins = dst.rglob("._*")
        else:
            shutil.copy(local, dst)
            twins = [dst.parent / f"._{dst.name}"]
        # macOS stamps written files with xattrs (com.apple.provenance) and FAT keeps them as
        # `._name` AppleDouble files, which show up as junk on the Kindle. Remove them.
        for tw in twins:
            try:
                tw.unlink()
            except OSError:
                pass

    def get(self, rel, local):
        src = self._p(rel)
        if not src.exists():
            return False
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, local)
        return True

    def exists(self, rel):
        return self._p(rel).exists()

    def mkdir(self, rel):
        self._p(rel).mkdir(parents=True, exist_ok=True)

    def listdir(self, rel):
        p = self._p(rel)
        return sorted(os.listdir(p)) if p.is_dir() else []

    def remove(self, rel):
        p = self._p(rel)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


class SSH(Transport):
    name = "ssh"

    def __init__(self, host: str, port: int):
        self.host, self.port = host, port
        self.opts = ["-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8"]

    def _abs(self, rel: str) -> str:
        return rel if rel.startswith("/") else f"{DEVICE_ROOT}/{rel}"

    def shell(self, cmd: str) -> str:
        r = subprocess.run(["ssh", *self.opts, "-p", str(self.port), f"root@{self.host}", cmd],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"ssh failed ({r.returncode}): {r.stderr.strip()}")
        return r.stdout

    def put(self, local, rel):
        dst = self._abs(rel)
        self.shell(f"mkdir -p {shlex.quote(str(Path(dst).parent))}")
        flag = ["-r"] if Path(local).is_dir() else []
        subprocess.run(["scp", *self.opts, "-O", "-P", str(self.port), *flag, str(local),
                        f"root@{self.host}:{dst}"], check=True, timeout=600)

    def get(self, rel, local):
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["scp", *self.opts, "-O", "-P", str(self.port),
                            f"root@{self.host}:{self._abs(rel)}", str(local)], capture_output=True)
        return r.returncode == 0

    def exists(self, rel):
        return self.shell(f"[ -e {shlex.quote(self._abs(rel))} ] && echo y || true").strip() == "y"

    def mkdir(self, rel):
        self.shell(f"mkdir -p {shlex.quote(self._abs(rel))}")

    def listdir(self, rel):
        return sorted(self.shell(f"ls -1 {shlex.quote(self._abs(rel))} 2>/dev/null || true").split())

    def remove(self, rel):
        self.shell(f"rm -rf {shlex.quote(self._abs(rel))}")

    def firmware(self) -> str:
        return self.shell("cat /etc/prettyversion.txt 2>/dev/null || cat /etc/version.txt").strip()


def connect(state: State, prefer: str = "auto") -> Transport:
    if prefer in ("auto", "ssh") and state.host:
        t = SSH(state.host, state.port)
        try:
            t.shell("true")
            return t
        except Exception as e:  # noqa: BLE001
            if prefer == "ssh":
                raise
            print(f"  (Wi-Fi/SSH to {state.host}:{state.port} not reachable: {e}; trying USB)")
    root = usb_root()
    if root and prefer in ("auto", "usb"):
        return USB(root)
    if usb_seen_as_mtp() and state.model not in MTP_MODELS:
        raise RuntimeError(
            "The Kindle is plugged in but is not sharing its storage. That happens while KOReader is\n"
            "  open (the Kindle only shares it from the Amazon home screen) or while it is asleep.\n"
            "  On the Kindle: KOReader menu > Exit (or wake it up), and it appears within a few seconds.\n"
            "  Or skip the cable: KOReader > Tools > More tools > SSH server, then `ckindle connect <ip>`.")
    if usb_seen_as_mtp():
        raise RuntimeError(
            "A Kindle is plugged in but macOS can't mount it (newer Paperwhites use MTP).\n"
            "  Before jailbreak: copy files with OpenMTP (https://openmtp.ganeshrvel.com).\n"
            "  After jailbreak:  start KOReader's SSH server and run `ckindle connect <ip>`.")
    raise RuntimeError("No Kindle found. Plug it in over USB, or run `ckindle connect <kindle-ip>` "
                       "once SSH is running on it.")
