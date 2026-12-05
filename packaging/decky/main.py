"""Eyepiece for Decky Loader: starts and stops eyepiece-pc, which streams the screen to the goggles.

The plugin runs as root (plugin.json): KMS screen capture needs CAP_SYS_ADMIN, and the goggles' USB
interface needs a permission SteamOS has no udev rule for. eyepiece-pc is the bundled build under
bin/ (the AppDir of the AppImage, with its FFmpeg libraries).

eyepiece-pc follows what gamescope does when a game starts or exits (another plane, size or format)
without dropping the connection. The watchdog here is the last resort: it restarts eyepiece-pc when
it exited by itself, and when the display's primary planes changed and no frame was captured since.
"""

import asyncio
import os
import re
import signal
import subprocess
import threading
import time
from collections import deque

import decky

APPDIR = os.path.join(decky.DECKY_PLUGIN_DIR, "bin")
BINARY = os.path.join(APPDIR, "usr", "bin", "eyepiece-pc")
LIBRARIES = os.path.join(APPDIR, "usr", "lib")
LOG = os.path.join(decky.DECKY_PLUGIN_LOG_DIR, "eyepiece-pc.log")
LOG_LIMIT = 2 * 1024 * 1024
# no web UI and nothing saved; ride out the goggles being unplugged or switched off
ARGUMENTS = ["--no-web", "--source", "kms", "--reconnect", "--stats-interval", "1"]
STOP_TIMEOUT_S = 5
WATCH_INTERVAL_S = 1.0
# after the planes changed, this many statistics lines (one a second) without a captured frame
# mean that the capture did not follow the change
STALLED_LINES = 4
CAPTURED = re.compile(r"pc: cap\s+([0-9.]+) fps")
# an exit sooner than this after a start counts as a failed start
FAILED_START_S = 5
MAX_FAILED_STARTS = 5


def _environment() -> dict:
    # a clean environment: Decky's own LD_LIBRARY_PATH must not reach the bundled libraries
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": decky.DECKY_USER_HOME,
        "LD_LIBRARY_PATH": LIBRARIES,
    }


def _last_lines(path: str, count: int) -> list[str]:
    try:
        with open(path, "r", errors="replace") as log:
            return [line.rstrip() for line in deque(log, maxlen=count) if line.strip()]
    except OSError:
        return []


def _note(text: str) -> None:
    """A line of the plugin's own in eyepiece-pc's log, so one file tells the whole story."""
    decky.logger.info(text)
    try:
        with open(LOG, "a") as log:
            log.write(f"[plugin {time.strftime('%H:%M:%S')}] {text}\n")
    except OSError:
        pass


def primary_planes(listing: str) -> tuple[str, ...]:
    """The active primary planes in `eyepiece-pc --list` output, without their framebuffer IDs
    (those change with every frame): `plane  52 Primary crtc  62 eDP-1  fb 104: 800x1280 XR24 mod 0x..`
    """
    planes = []
    for line in listing.splitlines():
        words = line.split()
        if len(words) > 2 and words[0] == "plane" and words[2] == "Primary" and ":" in line:
            head, _, framebuffer = line.partition(":")
            planes.append(" ".join(head.split()[:-2]) + ":" + " ".join(framebuffer.split()))
    return tuple(sorted(planes))


def captured_rates(log_text: str) -> list[float]:
    """The capture rates of the statistics lines in a piece of eyepiece-pc's log."""
    return [float(rate) for rate in CAPTURED.findall(log_text)]


def _log_size() -> int:
    try:
        return os.path.getsize(LOG)
    except OSError:
        return 0


def _log_since(offset: int) -> str:
    try:
        with open(LOG, "r", errors="replace") as log:
            log.seek(offset)
            return log.read()
    except OSError:
        return ""


def _planes() -> tuple[str, ...] | None:
    try:
        result = subprocess.run(
            [BINARY, "--list"], capture_output=True, text=True, timeout=5, env=_environment(), cwd=APPDIR
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return primary_planes(result.stdout) if result.returncode == 0 else None


class Plugin:
    process: subprocess.Popen | None = None
    # what the user asked for; the watchdog works towards it
    wanted = False
    watchdog: asyncio.Task | None = None
    planes: tuple[str, ...] | None = None
    started_at = 0.0
    failed_starts = 0
    restarts = 0
    message = ""
    # start, stop and the watchdog step run in worker threads: one at a time
    lock = threading.Lock()

    def _running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _status(self) -> dict:
        return {
            "running": self.wanted and self._running(),
            "wanted": self.wanted,
            "restarts": self.restarts,
            "message": self.message,
            "log": _last_lines(LOG, 6),
        }

    def _stop_process(self) -> None:
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            # SIGTERM ends the session cleanly: the bridge on the goggles exits with it
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                decky.logger.warning("eyepiece-pc ignored SIGTERM; killing it")
                process.kill()
                process.wait()
        self.process = None

    def _start_process(self) -> None:
        try:
            # Decky's installer does not keep the zip's file modes
            os.chmod(BINARY, 0o755)
        except OSError as error:
            decky.logger.warning("chmod %s: %s", BINARY, error)
        os.makedirs(decky.DECKY_PLUGIN_LOG_DIR, exist_ok=True)
        try:
            if os.path.getsize(LOG) > LOG_LIMIT:
                os.replace(LOG, LOG + ".1")
        except OSError:
            pass
        self.planes = _planes()
        _note(f"starting eyepiece-pc; primary planes: {self.planes}")
        with open(LOG, "a") as log:
            self.process = subprocess.Popen(
                [BINARY, *ARGUMENTS],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=_environment(),
                cwd=APPDIR,
            )
        self.started_at = time.monotonic()

    def _restart(self, reason: str) -> None:
        _note(f"restarting the stream: {reason}")
        self.restarts += 1
        self._stop_process()
        self._start_process()

    def _check(self, changed: int) -> int:
        """One watchdog step (blocking). Returns 0, or the log offset at which changed planes
        were noticed and from which the statistics are being watched."""
        with self.lock:
            return self._check_locked(changed)

    def _check_locked(self, changed: int) -> int:
        if not self.wanted:
            return 0
        if not self._running():
            code = self.process.returncode if self.process else None
            if time.monotonic() - self.started_at < FAILED_START_S:
                self.failed_starts += 1
                if self.failed_starts >= MAX_FAILED_STARTS:
                    self.wanted = False
                    self.message = f"eyepiece-pc keeps failing to start (exit code {code}); see the log"
                    _note(self.message)
                    return 0
            else:
                self.failed_starts = 0
            self._restart(f"eyepiece-pc exited by itself (exit code {code})")
            return 0
        if time.monotonic() - self.started_at >= FAILED_START_S:
            self.failed_starts = 0
        if changed:
            # the first line may still cover time before the change
            rates = captured_rates(_log_since(changed))[1:]
            if any(rate > 0 for rate in rates):
                return 0  # eyepiece-pc followed the change
            if len(rates) >= STALLED_LINES:
                self._restart("the planes changed and nothing was captured since")
                return 0
            return changed
        planes = _planes()
        if planes is None or planes == self.planes:
            return 0
        _note(f"primary planes changed from {self.planes} to {planes}")
        self.planes = planes
        return max(_log_size(), 1)

    async def _watch(self) -> None:
        changed = 0
        while True:
            await asyncio.sleep(WATCH_INTERVAL_S)
            try:
                changed = await asyncio.to_thread(self._check, changed)
            except Exception:  # the watchdog must survive anything
                decky.logger.exception("watchdog step failed")

    def _locked(self, action) -> None:
        with self.lock:
            action()

    async def status(self) -> dict:
        return self._status()

    async def start(self) -> dict:
        if not (self.wanted and self._running()):
            self.wanted = True
            self.failed_starts = 0
            self.restarts = 0
            self.message = ""
            await asyncio.to_thread(self._locked, self._start_process)
        return self._status()

    async def stop(self) -> dict:
        self.wanted = False
        await asyncio.to_thread(self._locked, self._stop_process)
        _note("stream switched off")
        return self._status()

    async def _main(self):
        decky.logger.info("Eyepiece loaded; eyepiece-pc at %s", BINARY)
        self.watchdog = asyncio.get_event_loop().create_task(self._watch())

    async def _unload(self):
        self.wanted = False
        if self.watchdog:
            self.watchdog.cancel()
        self._stop_process()

    async def _uninstall(self):
        self.wanted = False
        self._stop_process()
