# Steam Deck (Decky Loader plugin)

`packaging/decky` is a [Decky Loader](https://decky.xyz) plugin for SteamOS: one switch in the Quick Access
menu that starts and stops streaming the Deck's screen to the goggles. It bundles `eyepiece-pc` and its FFmpeg
libraries, so nothing else is installed. It is untested on a Deck so far.

## Installing

1. Install Decky Loader (EmuDeck offers it, or see decky.xyz).
2. In Decky's settings, enable **Developer mode**, then **Developer > Install Plugin from ZIP File** and
   choose `Eyepiece-<version>.zip`.
3. Connect the goggles (running tinkerglass with the PC Display mod) over USB, open the Quick Access menu
   (the … button), **Decky > Eyepiece**, and switch **Stream to goggles** on.

## What it does

- The switch runs `eyepiece-pc --no-web --source kms --reconnect --stats-interval 1`: KMS capture of the screen, the best
  available encoder (VAAPI on the Deck), default bitrate and frame rate, no web UI and no saved settings.
  `--reconnect` keeps it running while the goggles are unplugged or off.
- The plugin runs as root (`"flags": ["root"]`): KMS capture needs CAP_SYS_ADMIN, and SteamOS has no udev
  rule for the goggles' USB interface.
- When a game starts or exits, gamescope changes what it scans out. `eyepiece-pc` follows that without
  dropping the connection: KMS capture moves to the plane that now shows the picture and rides out
  framebuffers that vanish during the switch, and the encoder is reopened (one keyframe) when the capture's
  size or format changed.
- A watchdog in the plugin is the last resort: once a second it checks, and restarts `eyepiece-pc` when it
  exited by itself, or when the display's primary planes changed and no frame was captured in the seconds
  after. Plane changes and restarts are in the log as `[plugin …]` lines.
- Switching off sends SIGTERM, which ends the session and the bridge on the goggles. Unloading or
  uninstalling the plugin stops the stream too.
- Below the switch the panel shows the last lines of `eyepiece-pc`'s output; the output of all runs
  is in Decky's log directory for the plugin, `~/homebrew/logs/Eyepiece/eyepiece-pc.log`.

## Building the zip

```sh
(cd web && pnpm install --frozen-lockfile && pnpm build)   # the AppImage build wants the web UI built
packaging/linux/build-appimage-docker.sh                   # Linux x86_64 eyepiece-pc and its libraries
packaging/decky/build-zip.sh                               # → packaging/decky/out/Eyepiece-<version>.zip
```

The AppImage build needs an x86_64 machine: emulated on an Apple Silicon Mac, `rustc` crashes under Docker's
QEMU (FFmpeg still builds). There, cross-compile the binary in an arm64 container and take the libraries from
a released AppImage with the same FFmpeg version, unpacked:

```sh
packaging/decky/build-binary-cross.sh        # → target/appimage-docker/cross-target/eyepiece-pc (KMS capture only)
unsquashfs -o OFFSET -d appdir eyepiece-pc-<version>-linux-x86_64.AppImage   # OFFSET: the end of the ELF runtime
BINARY="$PWD/target/appimage-docker/cross-target/eyepiece-pc" VERSION=<version> packaging/decky/build-zip.sh appdir
```

The zip needs SteamOS with glibc 2.39 or newer (SteamOS 3.6 and later).
