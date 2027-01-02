#!/usr/bin/env python3
"""Eyepiece over an existing authorized USB ADB connection, without installation."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import selectors
import shutil
import tempfile
import signal
import subprocess as sp
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent

# Check the actual mounts in the same shell that would run the bridge. A RAM
# bundle alone says nothing about the filesystem used by core.display.
PREFLIGHT = r"""
set -eu
fail() { echo "Refus : $*" >&2; exit 1; }
ram() {
    [ "$(stat -f -c %T "$1" 2>/dev/null)" = tmpfs ] || fail "$1 hors tmpfs ou inaccessible"
}
base=/vendor/tinkerglass
bridge=$base/current/mods/pcdisplay/bin/pcdisplay_bridge
ram "$base"
[ -x "$bridge" ] || fail "PC Display absent"
ram "$bridge"
[ ! -e /dev/usb-ffs/tgv/ep1 ] || fail "interface vidéo native active"
"""


def choose_transport(devices, serial):
    # -d selects one USB device. Pin its transport ID across re-enumerations.
    matches = []
    for line in devices.splitlines():
        cols = line.split()
        if len(cols) < 3 or cols[:2] != [serial, "device"]:
            continue
        if not {"product:e3t_zv902", "device:e3t_zv902"}.intersection(cols):
            continue
        matches.extend(f[13:] for f in cols if re.fullmatch(r"transport_id:[0-9]+", f))
    if len(matches) != 1:
        raise RuntimeError("Connect one authorized Goggles 3 over USB and close the WebUSB tab.")
    return matches[0]


def device(adb):
    devices = sp.check_output([adb, "devices", "-l"], text=True, timeout=10)
    serial = sp.check_output([adb, "-d", "get-serialno"], text=True, timeout=10).strip()
    return [adb, "-t", choose_transport(devices, serial)]


def port_number(text):
    if re.fullmatch(r"[1-9][0-9]{0,4}", text) and int(text) <= 65535:
        return text
    raise RuntimeError("Port invalide.")


def wait_listener(proc):
    deadline = time.monotonic() + 10
    buffer = b""
    ready = False
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while selector.select(max(0, deadline - time.monotonic())):
            chunk = os.read(proc.stdout.fileno(), 4096)
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                msg = line.decode(errors="replace").strip()
                print(msg, file=sys.stderr)
                if msg == "[tinkerglass] GUI plane hidden by core.display":
                    ready = True
                match = re.fullmatch(r"\[tinkerglass\] listening on 127\.0\.0\.1:(\d+)", msg)
                if match:
                    if not ready:
                        raise RuntimeError("Affichage indisponible, arrêt de la session.")
                    return port_number(match[1])
            if len(buffer) > 65536 or time.monotonic() > deadline:
                break
    raise RuntimeError("Le pont temporaire ne répond pas.")


@contextmanager
def forward(adb, remote):
    local = port_number(sp.check_output(
        [*adb, "forward", "tcp:0", f"tcp:{remote}"], text=True, timeout=8).strip())
    try:
        yield f"127.0.0.1:{local}"
    finally:
        sp.run([*adb, "forward", "--remove", f"tcp:{local}"], timeout=8, check=True)


def program(name):
    return (ROOT / name).read_text(encoding="utf-8") + "\n"


def serve(adb, pid, portfile):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", pid):
        raise ValueError("Invalid menu PID")
    command = PREFLIGHT + f"requested={pid}\n" + program("menu_bridge.sh") + program("menu_connect.sh")
    proc = sp.Popen([*adb, "shell", "-T", command], stdout=sp.PIPE, stderr=sp.STDOUT,
                    stdin=sp.DEVNULL, start_new_session=True)
    try:
        remote = wait_listener(proc)
        reader = threading.Thread(target=shutil.copyfileobj, args=(proc.stdout, sys.stderr.buffer),
                                  daemon=True)
        reader.start()
        with forward(adb, remote) as host:
            tmp = portfile.with_suffix(".tmp")
            tmp.write_text(host.split(":")[1] + "\n", encoding="ascii")
            tmp.replace(portfile)
            print("PC Display prêt. Dans un second terminal, lance Bureau.command.", flush=True)
            print(f"Native client: eyepiece-pc --no-web --no-launch --video0 --codec h264 --host {host}", flush=True)
            try:
                proc.wait()
            finally:
                portfile.unlink(missing_ok=True)
        reader.join(timeout=1)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def watch_menu(adb, portfile):
    """Hold the volatile menu session only for this ADB transport."""
    script = PREFLIGHT + program("ram_display.sh") + program("menu_bridge.sh") + program("ram_menu.sh")
    guard = sp.Popen([*adb, "shell", "-T", "sh -s"], stdin=sp.PIPE, stdout=sp.PIPE,
                     start_new_session=True, text=True, bufsize=1)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(0.65):
            try:
                guard.stdin.write("poll\n")
                guard.stdin.flush()
            except (OSError, ValueError):
                return

    thread = threading.Thread(target=heartbeat, daemon=True)
    ready = False
    try:
        guard.stdin.write(script.rstrip() + "\n")
        guard.stdin.flush()
        for line in guard.stdout:
            event = line.strip()
            if event == "MENU_READY" and not ready:
                ready = True
                thread.start()
                print("Menu prêt. Choisir PC Display dans les lunettes.", flush=True)
                continue
            click = re.fullmatch(r"MENU_CLICK ([1-9][0-9]{0,8})", event)
            if ready and click:
                print("PC Display sélectionné. Ouverture de l’écran d’attente.", flush=True)
                try:
                    serve(adb, click[1], portfile)
                except sp.CalledProcessError as exc:
                    print(f"Client terminé (code {exc.returncode}).", file=sys.stderr)
                except (RuntimeError, sp.TimeoutExpired) as exc:
                    print(f"Session interrompue ({type(exc).__name__}).", file=sys.stderr)
                print("En attente du prochain clic PC Display.", flush=True)
        if not ready or guard.wait(timeout=5):
            raise RuntimeError("Écoute du menu indisponible.")
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(timeout=2)
        guard.stdin.close()
        guard.stdout.close()
        guard.wait(timeout=30)


def runtime():
    path = Path(tempfile.gettempdir()) / f"eyepiece-menu-{os.getuid()}"
    path.mkdir(exist_ok=True, mode=0o700)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise RuntimeError("Unsafe local runtime directory")
    return path


def main():
    import fcntl
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="read-only preflight")
    args = parser.parse_args()
    adb = shutil.which("adb")
    if not adb:
        raise RuntimeError("adb is missing. Install Android Platform Tools first.")
    target = device(adb)
    if args.check:
        sp.run([*target, "shell", "-T", PREFLIGHT + program("ram_display.sh").split("stage_ram() {")[0]],
               check=True, timeout=10)
        print("RAM session found, no changes made.")
        return
    folder = runtime()
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        portfile = folder / "port"
        portfile.unlink(missing_ok=True)
        watch_menu(target, portfile)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        print("Fin de session.")
    except sp.CalledProcessError as exc:
        sys.exit(f"ADB failed (exit {exc.returncode}).")
    except sp.TimeoutExpired:
        sys.exit("ADB timeout. Check the goggles and USB connection.")
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
