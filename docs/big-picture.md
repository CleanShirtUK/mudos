# Mudos Desktop Big Picture Mode (FR-7)

Mudos Desktop can launch `mudos-shell --desktop` inside a full-screen window
connected to the desktop-mode daemon (`MUDOS_SOCKET=<desktop socket>` and
`MUDOS_DESKTOP_MODE=1`). When `Ui.desktopMode` is active, console-only OS
settings and hardware overlays are hidden or adapted so the desktop host keeps
ownership of networking, storage, display, updates, and power.

## Console-Only Pages and Actions

| Page / Action | Console OS | Desktop Big Picture (`--desktop`) |
|---|---|---|
| `Network` | Manages Wi-Fi / Ethernet via NetworkManager | Hidden (managed by host desktop) |
| `Controllers` | Configures `mudos-inputd` / InputPlumber | Hidden (managed by host desktop / SDL) |
| `Display and sleep` | Sets gamescope mode, refresh, idle sleep | Hidden (managed by host desktop) |
| `Storage` | Formats/mounts drives & moves game libraries | Hidden (managed by host desktop) |
| `Remote access and companion` | SSH keys, remote access, phone pairing | Hidden (console-only service) |
| `Sunshine` | Console streaming host service | Hidden (console-only service) |
| `Updates` | OS snapshots, `pacman`, and OTA updates | Hidden (updated via desktop installer/package) |
| `BC-250 hardware` | CU unlock, fan curve, SMU overclock | Hidden (BC-250 console only) |
| `About and reset` | Factory reset & offline OS restore | Hidden (console-only recovery) |
| `Power` | Sleep, Restart, Turn off | Replaced with **Exit Big Picture** (`Qt.quit()`) |
| `NoControllerOverlay` | Blocks screen with Bluetooth pairing QR | Disabled (keyboard and mouse always work) |
| `OnboardingPage` / `LibrarySetupPage` | First-boot console wizard | Skipped (done in Mudos Desktop GTK UI) |
| `Sound`, `Appearance`, `Accounts`, `Saves`, `Performance`, `Post-processing`, `Proton`, `Artwork`, `Language and time` | Full console settings | Kept enabled |

## Launching from Mudos Desktop

Mudos Desktop locates `mudos-shell` in `PATH`, `/usr/bin/mudos-shell`, or
`<repo>/shell/build/mudos-shell`, spawns `mudos-shell --desktop` with
`MUDOS_SOCKET` pointing to the active desktop daemon socket, hides the GTK
window while Big Picture runs, and restores it cleanly when Big Picture exits.
