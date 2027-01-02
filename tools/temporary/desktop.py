#!/usr/bin/env python3
"""Share the desktop with the waiting PC Display bridge. Standard library only."""
import argparse
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess as sp
import sys
import threading

from relay import port_number, runtime

# v0.4.0 requests a full-panel opaque GFX1 pane even for normal 2D
# video. Adapt exactly that geometry to VIDEO0 on the first Configure.
# The H.264 payload and the bridge's real ConfigureAck pass unchanged.
def varint(n):
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def take_int(data, pos):
    n = 0
    for shift in range(0, 64, 7):
        if pos >= len(data):
            raise ValueError("short varint")
        b = data[pos]
        pos += 1
        n |= (b & 127) << shift
        if b < 128:
            return n, pos
    raise ValueError("oversized varint")


def fields(data):
    pos, out = 0, {}
    while pos < len(data):
        tag, pos = take_int(data, pos)
        key, kind = divmod(tag, 8)
        if not key or key in out or kind not in (0, 2):
            raise ValueError("unexpected field")
        value, pos = take_int(data, pos)
        if kind == 2:
            end = pos + value
            if end > len(data):
                raise ValueError("short field")
            value = data[pos:end]
            pos = end
        out[key] = value
    return out


def pack(values):
    out = bytearray()
    for k, v in values.items():
        if isinstance(v, bytes):
            out += varint(k * 8 + 2) + varint(len(v)) + v
        else:
            out += varint(k * 8) + varint(v)
    return bytes(out)


def menu_info(packet):
    msg = fields(packet)
    info = fields(msg[59])
    if (info.get(1), info.get(2), info.get(3)) != (4, 1920, 1080):
        raise ValueError("expected a v4 1920x1080 bridge")
    # The local adapter handles the client's opaque, full-size pane.
    info[6] = info.get(6, 0) | 8
    msg[59] = pack(info)
    return pack(msg)


def video0(packet):
    msg = fields(packet)
    if 65 not in msg:
        if 51 not in msg:
            raise ValueError("expected Configure or Ping")
        return packet, False
    config = fields(msg[65])
    if config.get(1, 0) or config.get(2, 0) or set(config) - {1, 2, 3}:
        raise ValueError("expected H.264 mono")
    if 3 in config:
        pane = fields(config.pop(3))
        if (pane.get(1, 0), pane.get(2, 0), pane.get(3), pane.get(4), pane.get(5)) != (0, 0, 1920, 1080, 2):
            raise ValueError("only a full-size opaque pane is supported")
        if set(pane) - {1, 2, 3, 4, 5}:
            raise ValueError("unknown pane fields")
    msg[65] = pack(config)
    return pack(msg), True


def receive(sock):
    def exact(n):
        buf = bytearray()
        while len(buf) < n:
            block = sock.recv(n - len(buf))
            if not block:
                raise EOFError("connection closed")
            buf.extend(block)
        return bytes(buf)
    size, = struct.unpack(">I", exact(4))
    if not 0 < size <= 65536:
        raise ValueError("invalid handshake size")
    return exact(size)


def send(sock, data):
    sock.sendall(struct.pack(">I", len(data)) + data)


def pump(source, dest):
    try:
        while True:
            data = source.recv(131072)
            if not data:
                break
            dest.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (source, dest):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def adapt(client, bridge):
    client.settimeout(8)
    bridge.settimeout(8)
    send(client, menu_info(receive(bridge)))
    bridge.settimeout(None)
    upstream = threading.Thread(target=pump, args=(bridge, client), daemon=True)
    upstream.start()
    while True:
        payload, configured = video0(receive(client))
        send(bridge, payload)
        if configured:
            break
    client.settimeout(None)
    pump(client, bridge)
    upstream.join(timeout=2)


def run(binary, port, args, fps=60):
    native = "--video0" in sp.check_output([binary, "--help"], text=True, timeout=10)
    base = [binary, "--no-web", "--no-launch", "--codec", "h264", "--fps", str(fps),
            "--opentrack", "", *args]
    if native:
        return sp.call([*base, "--video0", "--host", f"127.0.0.1:{port}"])
    version = sp.check_output([binary, "--version"], text=True, timeout=10).strip()
    if version != "eyepiece-pc 0.4.0":
        raise RuntimeError("Use eyepiece-pc v0.4.0 or a build with --video0.")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.5)
        child = sp.Popen([*base, "--host", f"127.0.0.1:{listener.getsockname()[1]}"])
        try:
            while child.poll() is None:
                try:
                    client, _ = listener.accept()
                except socket.timeout:
                    continue
                listener.close()
                with client, socket.create_connection(("127.0.0.1", int(port)), timeout=5) as bridge:
                    adapt(client, bridge)
                break
            return child.wait(timeout=8)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except sp.TimeoutExpired:
                    child.kill()
                    child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--fps", type=int, choices=range(10, 101), default=60)
    parser.add_argument("--test", action="store_true", help="five-second pattern without screen capture")
    opt = parser.parse_args()
    candidates = [opt.binary] if opt.binary else [
        Path(__file__).resolve().parents[2] / "target/release/eyepiece-pc",
        Path("/Applications/Eyepiece.app/Contents/MacOS/eyepiece-pc"),
        Path.home() / "Applications/Eyepiece.app/Contents/MacOS/eyepiece-pc",
        Path(__file__).resolve().parent / "Eyepiece.app/Contents/MacOS/eyepiece-pc",
    ]
    binary = next((p for p in candidates if p.is_file() and os.access(p, os.X_OK)), None)
    if not binary:
        raise RuntimeError("Place Eyepiece.app dans Applications.")
    path = runtime() / "port"
    if not path.is_file():
        raise RuntimeError("Lance Menu.command puis sélectionne PC Display dans les lunettes.")
    port = port_number(path.read_text().strip())
    adb = shutil.which("adb")
    if not adb or not any(line.split()[1:2] == ["tcp:" + port] for line in
                          sp.check_output([adb, "forward", "--list"], text=True, timeout=5).splitlines()):
        raise RuntimeError("Redirection ADB absente. Relance le menu.")
    if opt.test:
        args = ["--source", "test", "--frames", "300", "--duration", "5", "--encoder", "x264"]
    elif sys.platform == "darwin":
        # Match the capture and encoding path used for the macOS 15 test.
        args = ["--source", "sck", "--encoder", "x264", "--cpu-scale"]
    else:
        args = ["--source", "pipewire", "--cursor", "--encoder", "x264", "--cpu-scale"]
        cards = sorted(Path("/dev/dri").glob("card[0-9]*"))
        if cards:
            args += ["--kms-device", str(cards[0])]
    return run(binary, port, args, opt.fps)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, EOFError, ValueError, RuntimeError, KeyError, TypeError, sp.SubprocessError) as exc:
        sys.exit(str(exc))
