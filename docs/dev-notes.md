# Working on Mudos: notes

What isn't obvious from the code: how to try a change on a real console,
where things log, and the traps found along the way. Product rules are in
[architecture.md](architecture.md); what is left to do is in
[backlog.md](backlog.md).

## The repository

| Folder | What it is |
|---|---|
| `daemon/mudosd` | The console service (Python, asyncio, JSON-RPC over a socket). Providers (stores, emulation, ports, Xodus/Game Pass) in `providers/` |
| `daemon/tests` | Unit tests: `cd daemon && python3 -m unittest discover -s tests -q` (all pass; run before every commit) |
| `shell` | The console UI: Qt 6 / QML, C++ in `src` (gamepad through SDL3, gamescope through XCB, themes) |
| `shell/themes` | Built-in themes (`theme.json`); each names a layout in `shell/qml/layouts/<id>/` |
| `desktop/mudos_desktop` | Mudos Desktop (GTK 4 / libadwaita): onboarding, the launcher, the USB creator that writes images and seeds |
| `recipes` | Data the daemon reads: emulated systems (`systems/*.toml`), ports, port setups, Flatpak and Kyty notes |
| `builds` | Image builds (pc, handheld, bc250) and the live installer (`builds/common/mudos-installer-ui`) |
| `system` | systemd units, helpers (`system/lib`), modprobe.d, installed by `install.sh` |
| `tools` | Test tools: `vpad.py` (needs python-evdev), `vpad_uinput.py` (no dependencies, what runs on a console) |

Branch: work goes to `dev`. Each fix also gets a line in `docs/backlog.md`
(and the details in `docs/known-issues.md` when there is more to say), with
its commit.

### Publishing a Dev console update

Push every tested commit on `dev` to `origin/dev` as soon as the change is
committed. Publish a GitHub prerelease for that exact commit in the same
session, before handing off for console testing. System › Console › Updates reads
published GitHub Releases, so a branch push alone leaves consoles on the
previous release.

From the `dev` checkout, set `tag` to the next unused `vYYYY.MM.DD-dev.N`
tag and `notes` to a file describing the change. Run these commands in order.

```sh
commit=$(git rev-parse HEAD) &&
    git push origin "$commit:refs/heads/dev" &&
    gh release create "$tag" --repo CleanShirtUK/mudos --target "$commit" \
        --prerelease --title "Mudos $tag" --notes-file "$notes" &&
    test "$(gh api "repos/CleanShirtUK/mudos/commits/$tag" --jq .sha)" = "$commit"
```

Existing consoles download the source archive for the tagged commit. Publish
ISO assets separately when there are new USB installation images.

GitHub returned `dev.9` before `dev.10` in its release list. The updater in
`df4945d` chooses by publication time and numeric version components. Consoles
still on dev.9 can see the one-time `v2026.12.18-dev.95` upgrade release, which
contains the fix and the dev.10 changes.

For the first console test, open **System › Console › Updates**, set **Get early
versions** to **On**, choose **Check for updates**, verify the offered tag, then
choose **Update Mudos** and **Restart now** when prompted. Check the installed
version before testing the change. From a terminal on the console,
`/usr/lib/mudos/mudos-update check` reports the installed and offered commits.

## Trying a change on a console

A console runs the daemon as the user `mudos` (`systemctl --user`, uid 1000)
and the shell inside `mudos-session` (gamescope). Root over SSH does the
installing.

**Daemon.** The service runs from `/usr/lib/mudos/daemon` (not
`/opt/mudos/daemon`, an older copy that still holds a working `mudosctl`).
Copy the changed files over, compile them, restart:

```sh
tar -C daemon -cf - mudosd/launcher.py | ssh root@<console> \
  'cd /usr/lib/mudos/daemon && tar -xf - && python3 -m py_compile mudosd/launcher.py'
ssh mudos@<console> 'systemctl --user restart mudosd'
```

Restart only with no game running, or the game is orphaned (the daemon loses
track of it). Flatpak emulators run in `app-flatpak-*.scope`, not
`mudos-game-*`:

```sh
systemctl --user list-units --no-legend \
  | grep -qE "mudos-game|app-flatpak-(net.rpcs3|net.pcsx2|dev.eden|io.github.stella)" \
  || pgrep -x rpcs3 && echo GAME || echo idle
```

**Shell.** Its source is kept on the console in `/root/mudos-shell-src`
(qml, src, themes, CMakeLists.txt) with a configured `build/`:

```sh
tar -C shell -cf - qml/Main.qml src/gamescope.cpp | ssh root@<console> \
  'cd /root/mudos-shell-src && tar -xf - && ninja -C build \
   && install -m755 build/mudos-shell /usr/bin/mudos-shell && pkill -x mudos-shell'
```

The session restarts the shell. A **new** QML file needs
`cmake -S . -B build` first (QML files are globbed), or the shell
crash-loops; after a crash loop, `systemctl reset-failed mudos-session`.
Never overwrite `/usr/lib/mudos/mudos-session` while it runs. A launch in the
first seconds after a shell restart fails with "the console display is not
ready": wait ~15 s.

**Recipes** go to `/usr/share/mudos/recipes`.

**Hardened consoles (without dev SSH):** On release/RC images (where `root` SSH login is disabled), stage updated files under `/tmp/` as `mudos@<console>`, then switch to `admin` (`su - admin` + `sudo`) or install via a signed OTA release through `mudos-update`. Do not cut unnecessary GitHub pre-releases during rapid same-day iteration to avoid exhausting GitHub's 60 req/hr unauthenticated API cap (though `mudos-update` also falls back to `releases.atom` + direct `mudos-release.json` manifests).

### Language and region

The console shell stores regional formats separately from the interface
language. `Format.qml` applies the selected locale to displayed dates,
times and numbers. Hardware temperatures are always shown in °C
(`Format.temperature`), whatever the region. Use the existing formatters when adding
those values to a screen. The operating system time zone follows the
separate Time zone preference.

Use `qsTr()` for new shell copy and placeholders for values inside a
sentence. To start a catalogue, run this from the repository root with Qt
Linguist tools installed.

```sh
mkdir -p shell/i18n
/usr/lib/qt6/bin/lupdate shell/qml shell/src -source-language en -target-language fr_FR -ts shell/i18n/qml_fr_FR.ts
```

The shell build embeds the generated QM files. Language and region
offers the languages present in the build.

**Calling the daemon:** `python3 /opt/mudos/daemon/mudosctl <object.method> key=value …`
as `mudos`. Method names are the camelCase of `rpc_snake_case` methods
(`library.launch game_id=…`, `library.quit`, `library.running`,
`gamepad.setButtons mode=positions`).

## Logs

- Daemon: the user journal (`journalctl --user -u mudosd`), loggers
  `mudosd.<module>`. A game's own output: its unit, `mudos-game-<id>`.
- Shell: the **system** journal (`journalctl -b _COMM=mudos-shell`), QML
  lines prefixed `qml:`. It logs what decides each Guide press
  (`guide: running … inFront … shown …`) and the launch and switch covers
  (`cover: launch|switch true|false settled …`), so these can be followed
  without a screen. Gamepad debug: category `mudos.gamepad`.

## Seeing and driving the screen

- `gamescopectl screenshot` (as `mudos`, `XDG_RUNTIME_DIR=/run/user/1000`)
  captures the game and Home but **not the overlay plane**: the guide, the
  launch cover, toasts. Check those through the shell's log lines instead.
- Pads: a uinput keyboard does not reach the shell under gamescope; a virtual
  Xbox 360 pad does (SDL hotplug). Use `tools/vpad_uinput.py` (as root, it
  reads `/run/vpad.fifo`; see its header). Quit it when done: it takes a
  player slot, and Kyty gives it player 1.
- Over SSH, never `pkill -f` or `pgrep -f` a pattern that is also in the
  SSH command line: it matches (and kills) its own shell. Match
  `/proc/<pid>/cmdline` in a loop, or `pkill -x`.
- A second shell can run on Xvfb with `MUDOS_NO_GAMEPAD=1 MUDOS_READONLY=1`
  to look at the UI without touching the console's state.

## Traps found so far

**QML**
- A property named `onSomething` is read as a signal handler (and comes back
  empty): never name tokens `on…`. Don't name properties `left`, `right`,
  `top`, `bottom` (anchor properties are FINAL).
- An object literal after a colon needs parentheses: `aside: ({ … })`.
- Toggling a `Behavior`'s `enabled` in the same update that changes the
  value is unreliable: vary the animation's duration instead (see
  `transitionCover` in Main.qml).

**Gamescope**
- The shell tags every window that appears while a game runs with the game's
  app id (`STEAM_GAME`), except Valve's Steam client windows. Home's app id
  is `0x6d756400`, not 769 (769 is Valve's client: gamescope would show
  Steam's window as Home).
- `Gamescope.gameShown` is "the game's window is in front";
  `gameSettled` is "the same window has stayed in front 1.2 s (or 6 s have
  passed)": the launch cover waits for it (F21).

**Themes**
- `aqua-glass` is the base every theme's tokens are merged over, even though
  it is archived. A layout leaves parts out and gets the `tabs` layout's.
- `"archived": true` in a built-in `theme.json` hides it (v1 is tested with
  Liquid and Blades only).

**Steam and Aurelia**
- Query Aurelia with `XDG_RUNTIME_DIR=/run/user/<mudos uid>` and
  `AURELIA_NO_SPAWN=1`, or it starts a second daemon (another Steam logon).
- Aurelia skips announcing presence while any `steam`/`steamwebhelper`
  process runs: friends then all look offline.
- `aurelia uninstall 993090` deletes the client's lsfg-vk build of Lossless
  Scaling (frame generation), not only the public copy.
- `aurelia --json login --qr` gives up when its stdin closes: keep a pipe
  open.
- Never hand Aurelia's refresh token to Steam's web login: Steam revokes it.

**Game Pass (Xodus)**
- Cloud saves are uploaded by the Nexus runtime's `xgameruntime.dll` inside
  the game's Wine process, in the background, and drained at a clean exit;
  `xodus-cli` only downloads at launch. See known-issues, *Game Pass:
  cloud-save upload after quitting* (B9).

**Saves**
- ludusavi's cloud commands print their JSON on stderr and read stdin: run
  them with `</dev/null`.

**RetroArch**
- Config is layered with `--appendconfig`: `retroarch.cfg` (ours), then
  `buttons-by-name.cfg` (F13, Nintendo systems, when *Match the names*),
  then an optional `override.cfg`.

**BC-250**
- It can't wake from sleep (s2idle; RTC and Wi-Fi wake both failed), so
  `canSuspend` is false on it. Don't test suspend remotely.
- GPU throttle: 83 °C, recovering at 78 (`GPU_THROTTLE_C`), the owner's
  decision. Overclock and graphics-core values are the owner's to choose.
- Stress tests and builds run the fans at full: loud. Ask before long CPU
  loads.
- The BC-250 tools (umr, the governor) come from the `[mudos-bc250]` package
  repository; CU unlock and the SMU overclock are Mudos's own or vendored
  (`builds/bc250/VENDOR.md`).

## Test harnesses

The Deck stress harness is in `tools/deck_stress.py` (O7, 2026-12-15).
It checks the foreground app, captures a frame with kmsgrab and checks the
system journal for session crashes. A kmsgrab frame holds one plane: over a
running game the toasts and the overlay are on another one. Read the planes
in use from `/sys/kernel/debug/dri/*/state` and pass `-plane_id` to ffmpeg to
capture the one you need. The other overnight harnesses and
logs stay in `~/mudos-overnight/` on the dev machine.
