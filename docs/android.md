# Android apps after v1

Keep this an experiment (L3). Try Waydroid with a small set of games on an
AMD handheld and an Intel PC first. Waydroid runs Android in a Linux container.
The player would see one library entry per app. Android owns the running game,
so closing the Linux command that opened it leaves the game running.

## What the console would need

* **Kernel.** Check each Mudos kernel for Android Binder IPC and shared memory
  (prefer memfd, older images use ashmem). Check that Waydroid can create or
  find the binder, hwbinder and vndbinder devices, for example through binderfs.
  A missing driver means a kernel build and update commitment.
  [Kernel requirements](https://docs.waydro.id/debugging/getting-essential-information)
  and [device setup](https://github.com/waydroid/waydroid/blob/main/tools/helpers/drivers.py).
* **Display.** Keep the Qt shell and Android in the same gamescope session.
  The console command in [mudos-session](../system/lib/mudos-session) sets up
  Xwayland. Check whether the shipped build needs `--expose-wayland` to accept
  native windows. Pass the shell's `WAYLAND_DISPLAY` and `XDG_RUNTIME_DIR` to
  the player's Waydroid session. Start with one full-screen Android surface.
  Check that gamescope can select it, show the Guide above it and give focus
  back to Qt on exit. Our X11 window tracking may miss that surface.
  [Gamescope options](https://github.com/ValveSoftware/gamescope/blob/master/src/main.cpp)
  and [Waydroid window options](https://docs.waydro.id/usage/waydroid-prop-options).
* **Graphics.** Try AMD and Intel with the Linux DRM render device and matching
  Mesa support in Android. Check the actual renderer and frame times on each
  chip. Include the BC250 as a separate test. Assume proprietary NVIDIA needs
  a separate investigation. On hybrid machines try the integrated GPU.
  SwiftShader uses the CPU and is only a fallback for testing.
  [Driver notes](https://wiki.archlinux.org/title/Waydroid)
  and [software rendering](https://docs.waydro.id/faq/get-waydroid-to-work-through-a-vm).
* **Space.** Budget 10 GiB free for the first trial. This is an estimate.
  Measure the system and vendor images under `/var/lib/waydroid`, a second
  copy during updates, temporary APK copies, installed games and growing saves.
  Charge user data under `$XDG_DATA_HOME/waydroid/data` (usually
  `~/.local/share/waydroid/data`) to the player. Check space on both filesystems.
  [Paths](https://github.com/waydroid/waydroid/blob/main/tools/config/__init__.py)
  and [APK staging](https://github.com/waydroid/waydroid/blob/main/tools/actions/app_manager.py).

## Getting and playing games

Use Waydroid's VANILLA x86-64 image. A player could choose a single trusted
Android package (APK) from their files, including an F-Droid download.
They could also install the
F-Droid client themselves in Android and use it for updates. Refresh the
library afterwards. Show the source and ask before installing. Keep the same
signing key for updates. Split packages need a different installer. ARM-only
games need translation, with its own performance and licence questions.
[Image choices](https://docs.waydro.id/usage/waydroid-command-line-options)
and [installing apps](https://docs.waydro.id/usage/install-and-run-android-applications).

Ship no Google services. There is no Play Store or Play Services. Games that
require Google sign-in, purchases, licence checks, Play Integrity or cloud
saves may refuse to start or lose features. Test offline play and saving
before counting a game as playable.

* **Controls.** Pass only the selected virtual pad to Android. Test buttons,
  triggers, sticks and reconnect. Keep Guide with Qt and prevent double
  input. Try pointer mode for taps and drags. Multi-touch games may need a
  touchscreen. [Android controller events](https://developer.android.com/games/sdk/game-controller/controller-input).
* **Sound.** Waydroid binds the session's PulseAudio socket. Test it with
  PipeWire's PulseAudio service, headphones, HDMI and mute. Check for sound
  after quit and after wake. [Container mounts](https://github.com/waydroid/waydroid/blob/main/tools/helpers/lxc.py).
* **Sleep and quit.** Freezing the launch command misses Android. Test pausing
  the app for the Guide, then freezing the container before host suspend and
  thawing it on wake. That affects every Android app. Test network loss,
  controller focus and saves over repeated cycles. Force-stop can lose unsaved
  progress. Prefer a game's own exit action when available.

## Access, removal and distribution

Root would install LXC and Waydroid, initialise and update verified images,
mount Binder devices and images, run the container service, grant limited
device access and set up a private bridge, DHCP, forwarding and firewall
rules. Review the service's D-Bus permissions, mounts and device rules.
Android shares our kernel. Restrict access to the render node, display,
audio and selected input. Keep home files, physical drives and other
controllers out. Keep Mudos and the session under the player's user.
[Container service](https://github.com/waydroid/waydroid/blob/main/tools/actions/container_manager.py)
and [network setup](https://github.com/waydroid/waydroid/blob/main/data/scripts/waydroid-net.sh).

Waydroid's shell needs root. Its app commands have no per-app stop.
For a lab trial, use an already authorised Android Debug Bridge (ADB)
connection to the container only. Debugging gives broad control over Android.
Block access from the LAN. For release, replace debugging with a tightly
scoped Android service that can stop only a validated app for this player.
Give the daemon no root shell or blanket sudo rights.
[Waydroid commands and privileges](https://github.com/waydroid/waydroid/blob/main/tools/__init__.py),
[Waydroid ADB](https://docs.waydro.id/faq/using-adb-with-waydroid)
and [Android force-stop](https://developer.android.com/tools/adb).

Offer separate choices to hide Android, uninstall one app (including its
private data), or erase Android. Before erase, offer game exports. For a full
backup, shut down Android, encrypt the player's data with ownership and file
attributes intact, and record the image versions. Test restoring to matching
images. Keys and some saves may be tied to the installation. After explicit
confirmation, erase the stopped user's data, shared media, cached entries and
debug authorisations. Remove system images only when no player uses them.
Include this data in factory reset. Check shared files left after uninstall.

Waydroid code uses GPL-3.0-or-later. Audit bundled components and provide
licence notices and corresponding source where required. Most Android open
source code uses Apache 2.0, with exceptions including GPLv2 kernel changes.
Check the exact LineageOS image, vendor binaries, codecs and any translation
layer separately before redistribution. Leave app licences to their publishers.
[Waydroid copyright](https://github.com/waydroid/waydroid/blob/main/debian/copyright)
and [Android licences](https://source.android.com/docs/setup/about/licenses).

## Three questions before shipping

1. Which of the games players want run, save and update on vanilla x86-64
   without Google services or ARM translation?
2. Can players finish a session with a pad, smooth graphics and sound, use the
   Guide, sleep, wake and quit back to Qt reliably on our target machines?
3. Can we afford the space, security patches, licences, backup and recovery
   work while keeping elevated access small and debugging off?

## Prototype limits

Android is off by default. For a development session, set the daemon database
setting `android_enabled` to boolean `true` and restart the daemon. Setting it
to `false` and restarting clears Android library entries and keeps the apps
and saves in Android. The provider assumes an existing Waydroid session. It reads
`waydroid app list` and hands launches to `waydroid app launch`.
Call `install_apk(path)` with the chosen local file and refresh the catalogue.
Call `stop(game)` with a catalogue entry. This targets the IP reported by
`waydroid status` on port 5555 through an existing ADB connection. Only
addresses in the [default Waydroid range](https://github.com/waydroid/waydroid/blob/main/data/scripts/waydroid-net.sh)
from `192.168.240.2` to `192.168.240.254` qualify. There is no fallback device.
The CLI can return before Android confirms an install or a window appears.
Verify the result in Android. The file picker, Guide integration, automatic
session management and data controls are future work.

This is a source review and a test plan. Kernel builds, image sizes, driver
support, app compatibility, ADB access, restore, redistribution rights and
the whole console session still need checks on the chosen release.
