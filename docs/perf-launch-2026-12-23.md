# Launch latency, pre-warming and background cost, 2026-12-23 (Steam Deck LCD)

Where the time goes between Play and the game, whether store clients can be
kept warm, and what Mudos costs while a game runs. Follows
`perf-baseline-2026-12-23.md`.

## How it was measured

- **Launches:** started over the daemon's RPC. `perf` tracepoints (process
  starts, GPU submissions), the journal and the daemon's own messages, on one
  clock. The end point is the start cover lifting on the game's window.
- **Cold** means the page cache was dropped. It is **not** a first launch after
  a boot: the Deck was not rebooted, and Valve's client was already running.
- **In play:** CPU per service over 120 s, then display flips over 40 s with
  Mudos normal, with `mudosd` stopped and Valve's client frozen, and normal
  again.
- On AC power. One run per case unless a range is given.

## 1. Launch times

Seconds from Play to the game on screen:

| Game | Cold | Warm | Warm | Biggest part |
|---|---|---|---|---|
| Steam, Descenders (native) | 7.7 | 6.4 | 6.1 | container and Aurelia, 3.3 |
| Epic, Oddworld Soulstorm | 15.0 | 12.7 | 14.1 | save check, 4.0 |
| GOG, Mirror's Edge | 13.7 | 12.5 | 11.2 | save check, 4.0 |
| Xbox, Balatro | 7.5 | 7.9 | 7.1 | xodus-cli, 4.2 |
| EA, NFS Payback, before the fix | 44.4 | 42.8 | 45.1 | register-install, 14.4 |
| EA, NFS Payback, after (88b6d443) | | 29.8 | | EA licence and game start, 17.8 |
| Ubisoft, Riders Republic | 61.4 | 67.5 | 53.2 | the game's own start, about 30 |
| RomM GBA, Apotris | 4.0 | 3.5 | 3.7 | save check, 1.6 |
| RomM PSP, Marvel Nemesis | 3.1 | 2.5 | 2.4 | |
| Port, Super Mario 64 | 2.1 | 2.1 | 2.0 | cover settle, 1.2 |

Battle.net was not measured: no game from it is installed.

### Timelines (warm, seconds)

| Step | Epic | GOG | Xbox | EA (after) | Ubisoft |
|---|---|---|---|---|---|
| Save check done, process started | 4.0 | 4.0 | 0.0 | 0.0 | 0.0 |
| Store tool done | 5.6 | 4.6 | 4.3 | 7.8 (includes a Proton start of its own) | 4.9 (4.4 to 15.5 between runs) |
| Proton script starts | 7.5 | 6.5 | 4.3 | 10.0 | 6.4 |
| Game process | 9.0 | 8.1 | 5.4 | not caught | 23.5 (Connect first, from 8.1) |
| Game on screen | 12.7 | 11.2 | 7.9 | 29.8 | 53.2 |

### Fixed cost, and waits that are ours

- **Fixed, about 3.3 s per umu game:** umu 0.4, container 1.4, Proton script
  0.25, Wine start 1.2. umu's update check adds little (0 to 0.5 s).
- **Ours, every launch:** the cover waits for 1.2 s of an unchanged window.
- **Ours, Epic and GOG with Home Saves:** two Ludusavi checks and rclone, one
  after the other.
- **Ours, EA:** `register-install` (fixed). Maxima then imports `wine.reg`
  through one more Proton start, although we set
  `MAXIMA_DISABLE_WINE_VERIFICATION`.
- **Steam with its client down:** the launch did not wait for the sign-in
  (fixed, af050c9f). It now waits for it, 5.3 s, and the game was up at 11.7 s
  (11.0 s before, unsigned).

## 2. Pre-warming store clients

| Store | Client in a launch | Verdict |
|---|---|---|
| Steam | Valve's client | **Already warm** from daemon start. Restore it after a session restart |
| Epic, GOG | none (legendary, gogdl) | Nothing to warm |
| EA | none (Maxima) | Nothing to warm; its cost is repeated Proton starts |
| Xbox | none (xodus-cli) | Nothing to warm |
| Ubisoft | Ubisoft Connect | **No**, as tested: the launch failed and the sign-in was lost |
| Battle.net | the Battle.net client | **Not tested**, to protect its sign-in |

- **Valve's client survives a freeze.** Frozen for 5 min, Steam had dropped the
  connection. After the thaw it reconnected with its saved token and was signed
  in 24 s later. Warm and idle it uses about 2% of a core and 660 MB.
- **It does not come back after a session restart.** It exited at 16:51, 16:54
  and 17:13 and stayed down until the next Steam launch, which then pays the
  5 s. The cause (gamescope restarting) is likely, not confirmed.
- **Ubisoft Connect, warm:** 87% of a core, 23% GPU and 2 GB when not frozen.
  A normal launch starts a second Connect beside it. The first logged
  "Ownership connection lost", the saved login was rewritten at that moment,
  and the game never started. Connect has asked for a login since. So whether
  a frozen Connect survives is **unknown**: that test ran signed out.
- **A warm container and wineserver instead** (no store client): `cmd /c exit`
  took 0.8 to 0.9 s rather than 3.1 to 3.7 s. That is about 2.3 s per Proton
  launch, in a test prefix, not yet with a game.

## 3. Cost while a game runs

Percent of one core (the Deck has eight threads):

| | Balatro | Apotris (GBA) | Mario Kart Wii | Soulstorm | NFS Payback | Riders |
|---|---|---|---|---|---|---|
| The game | 27 | 17 | 34 | 96 | 493 | 180 |
| Shell | 1.1 | 1.0 | 1.0 | 1.4 | 1.3 | 0.9 |
| mudosd and what it runs | 4.0 | 3.9 | 2.9 | 5.6 | 4.3 | 3.3 |
| mudos-inputd and what it runs | 3.2 | 3.4 | 3.3 | 3.2 | 4.2 | 2.5 |
| InputPlumber | 3.9 | 4.1 | 4.1 | 4.1 | 5.9 | 3.3 |
| Valve's client | 3.8 | 2.5 | 2.4 | 2.9 | 2.9 | 2.2 |
| gamescope | 4.1 | 3.6 | 3.7 | 4.1 | 11.9 | 2.7 |

**Stopping our work made no difference to frames.** With `mudosd` stopped and
Valve's client frozen, p99 was the same in all six games: 16.7 to 16.9 ms at
60 Hz, 33.4 ms in Riders (about 31 fps). The gain from trimming is power, which
was not measured.

Limits: title screens and menus, not play, with no memory pressure. The shell,
mudos-inputd and InputPlumber stayed on throughout.

What runs, and does not back off in a game:

| Work | How often | Cost |
|---|---|---|
| mudos-inputd runs `busctl` twice to look for pads | every 2 s, for ever | 1.2 to 1.8% of a core |
| mudosd runs `xdotool` five times for setup dialogs | every 2 s, first 5 min | part of mudosd's 2 to 3% in child processes |
| Storage scan (`findmnt`, `lsblk` twice) | every 10 s | small |
| `systemctl is-active sshd` | about every 2 s | only while something asks for the remote status; likely a companion page left open |
| Xalia, started by Proton in Balatro, Soulstorm and NFS | always | 1.8 to 2.4% of a core, about 118 MB |

Already right: the shell draws nothing behind a game (0 to 2 GPU submissions a
second).

## 4. Proposals, ranked

**1 to 3 are done (2026-12-23), measured on the Deck:**

| # | Commit | Before | After |
|---|---|---|---|
| 1 | 19484115 | client down until the next Steam launch, which waits about 5 s | client back and signed in 6 s after the new gamescope starts; next launch 6.1 s |
| 2 | 0ea4ffba | NFS Payback 28.1 to 29.8 s | 24.4 to 25.5 s (five launches) |
| 3 | 27730fbf | save check 4.0 s; Soulstorm 12.7 to 14.1 s, Mirror's Edge 11.2 to 12.5 s | about 2 s; 11.1 to 11.2 s, 10.1 s (one launch) |

- Confirmed for 1: the client exits as gamescope goes, 1 to 2 s before the new
  one starts.
- For 2, the setting covers only Maxima's Wine and runtime checks;
  `setup_wine_registry()` always runs. A wrapper was enough, so Maxima is not
  patched. On a new prefix the import still ran (4.0 s) and the repeat was
  skipped (0.07 s).
- NFS Payback stays black for its first 20 s or more after the cover lifts,
  with or without the wrapper. "On screen" in section 1 is its window, not its
  first picture.

| # | Change | Expected gain | Cost | Risk |
|---|---|---|---|---|
| 1 | Start Valve's client again after a session restart | about 5 s on the next Steam launch | small | low: must wait for the old one to exit |
| 2 | Stop Maxima's own `wine.reg` Proton start (patch, or find why the setting is ignored) | 3 to 5 s, every EA launch | small to medium | low to medium: a new prefix still needs it |
| 3 | Run the two Ludusavi checks together | about 1.4 s, Epic and GOG | small | low to medium: both may update its manifest at once |
| 4 | Cover settle from 1.2 s to about 0.5 s | 0.7 s, every launch | one number | a splash or launcher window may flash |
| 5 | Skip optima's ownership step (`--exe` may do it) | up to 4 to 15 s, Ubisoft | small | untested; needs Connect signed in |
| 6 | Start the container during the save check, and hold the game until it ends | up to about 2 s more, Epic and GOG | medium | high if the game ever starts before its saves arrive |
| 7 | Warm container and wineserver, started on the game's page | about 2.3 s, umu games | large | high: per game, fixed environment, one more thing to freeze and clean up |
| 8 | Less background work in a game: D-Bus signals instead of `busctl`, one `xdotool` search instead of five, storage from udev | 2 to 4% of a core | medium | low |
| 9 | Freeze Valve's client during other stores' games | 2 to 4% of a core | small | friends and chat stop; 24 s to sign in after |
| 10 | Xalia off for games | about 2% of a core, 118 MB | one variable | some game launchers may lose controller support |

Not recommended: a pre-warmed Ubisoft Connect.
