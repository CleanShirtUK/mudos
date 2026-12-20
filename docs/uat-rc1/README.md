# Mudos RC1 — User Acceptance Testing

End-to-end tester scripts for the first release candidate, one per platform.
Every case has an ID, preconditions, numbered steps, pass/fail criteria and a
result line. Work through a script top to bottom: later cases assume earlier
ones passed (for example, store cases assume onboarding is done).

| Script | Platform | Install path under test |
|---|---|---|
| [uat-desktop.md](uat-desktop.md) | Mudos Desktop on a Linux PC (CachyOS) | Update the existing Desktop install, launcher, USB Stick Creator |
| [uat-bc250.md](uat-bc250.md) | ASRock BC-250 | Factory restore from **System › Reset**, then **Update Mudos** to the RC |
| [uat-steam-deck.md](uat-steam-deck.md) | Steam Deck (LCD or OLED) | USB stick from Mudos Desktop, full-disk (erase) install |
| [uat-generic-pc.md](uat-generic-pc.md) | Generic desktop PC (AMD / Intel / NVIDIA) | USB stick from Mudos Desktop, **Install alongside existing OS** next to CachyOS |

## Build under test

| Item | Value |
|---|---|
| Release | `v2026.12.20-dev.22` (Dev channel pre-release) — record the exact tag you used |
| Images | `mudos-pc-v2026.12.20.iso`, `mudos-handheld-v2026.12.20.iso`, `mudos-bc250-v2026.12.20.iso` |
| Desktop | `mudos-desktop-v2026.12.20-dev.22` bundle, or `./desktop/install-desktop.sh --user` from the same commit |
| Commit | Shown in **System › Updates › Mudos** on a console and in the release notes |

Before starting, confirm all three images and the Desktop bundle in the
release come from the same commit (the release notes list it). A console that
reports a different commit in **System › Updates** is not running the build
under test.

## Test matrix

Legend: ● full test on that platform · ○ smoke test only · — not applicable.

| Area | Desktop | BC-250 | Steam Deck | Generic PC |
|---|---|---|---|---|
| Install / restore path | ● update | ● factory restore | ● USB, erase disk | ● USB, alongside CachyOS |
| USB Stick Creator & `MUDOS-SEED` | ● | — | ○ (consumes seed) | ○ (consumes seed) |
| Live installer (Wi-Fi, OSK, drives) | — | — | ● | ● |
| Dual-boot partitioning & UEFI | — | — | — | ● |
| Onboarding | ● | ● | ● | ● |
| Hardware tuning | — | ● 8-core / 40-CU / fans | ● TDP / refresh / brightness | ○ GPU / Vulkan sanity |
| Controllers & multi-controller | ○ | ● | ● built-in + external | ● |
| Steam, Epic, GOG | ● | ● | ● | ● |
| Game Pass, EA, Ubisoft, Battle.net | ○ | ● | ○ | ● |
| Emulation & native ports | ● | ● | ● | ○ |
| Kyty (PS5) | — | ● | — | — |
| Community clients (ReSkate, Northstar) | — | ● | — | ○ |
| Guide overlay, Controls, themes | ○ | ● | ● | ● |
| Available search (`Y: Search`) | — | ● | ○ | ● |
| Mods (F9) & Steam Workshop | ● | ● | ○ | ○ |
| Companion pairing (QR + 6-char code) | — | ● | ● | ● |
| Updates (Mudos vs System) & snapshots | ● Desktop update | ● | ● | ● |
| Recovery & factory restore | — | ● | ● on-disk recovery | ○ |
| Home Saves (Google Drive, SSH) | ○ | ● | ○ | ○ |
| Fluxer social / DMs | — | ● | ○ | ○ |
| Streaming (Sunshine / Moonlight) | — | ● | ○ | ○ |
| Housekeeping timers | — | ● | ○ | ○ |

## Prerequisites (all platforms)

- A Linux PC running CachyOS with Mudos Desktop (for the USB stick) and a
  **16 GB or larger USB stick** you can erase.
- A 2.4/5 GHz Wi-Fi network with known passphrase, plus wired Ethernet where
  the hardware has a port.
- Accounts: Steam (with at least one owned native Linux game and one Proton
  game, plus *skate.* and *Titanfall 2* for community-client cases), Epic, GOG,
  Xbox / Game Pass Ultimate or PC Game Pass, EA app, Ubisoft Connect,
  Battle.net, Google (Drive), Fluxer, RetroAchievements (optional).
- Keys: SteamGridDB API key, IGDB/Twitch client ID + secret, RomM server URL
  and API token (if testing RomM).
- An SSH server you control (for Home Saves over SSH) — any Linux box with
  `sshd` and a user account.
- Two or more game controllers (one Xbox-style, one PlayStation or Nintendo
  style, ideally one Bluetooth and one wired).
- A phone with a camera and a second computer on the same network (Companion,
  Moonlight).
- Legally owned game files for emulation (ROMs / disc images / firmware) and
  PS5 dumps for Kyty, if testing those.
- A notebook or the bug template below. Photograph screens where the
  screenshot tool can't reach (the Guide overlay, toasts and the live
  installer).

## Collecting logs

| Where | Command |
|---|---|
| Console daemon | `journalctl --user -u mudosd -b` (as `mudos`) |
| Console shell | `journalctl -b _COMM=mudos-shell` |
| A game's output | `journalctl --user -u 'mudos-game-*' -b` |
| Live installer | `/tmp/mudos-install.log` on the live USB (copy it off before restarting) |
| Mudos Desktop | Run `~/.local/bin/mudos-desktop` from a terminal and copy its output |
| Console (any) | **System › Remote access › Save logs** writes a bundle you can copy off |

## Bug report template

Copy this for every failure, and put its ID in the result line's Notes.

```
ID:              (e.g. PC-07 / BUG-PC-3)
Build:           v2026.12.20-dev.22 · commit <sha> · image <pc|handheld|bc250>
Platform:        BC-250 | Steam Deck LCD/OLED | PC (CPU / GPU / board) | Desktop (distro)
Test case:       <ID and title>
Severity:        Blocker | Major | Minor | Cosmetic
Steps:           1. …
Expected:        …
Actual:          …
Reproducible:    Always | Sometimes (n/m) | Once
Evidence:        photo/screenshot, log excerpt, time of failure
Workaround:      …
```

Severity guide: **Blocker** — data loss, cannot install/boot, cannot reach
Home, the other OS damaged; **Major** — a listed feature fails with no
workaround; **Minor** — fails with a workaround or cosmetic data issue;
**Cosmetic** — wording, layout, icons.

## Sign-off criteria

RC1 is accepted when, for every platform script:

1. All cases are executed and have a result (Pass, Fail with a bug, or
   **N/A** with a reason such as "no Battle.net account").
2. **Zero Blocker** bugs open. In particular: no data loss on the BC-250,
   Steam Deck or the PC's CachyOS install; every platform installs/restores and
   reaches Home; CachyOS still boots and its files are intact after the
   alongside install.
3. **No open Major** bug in the install, update, recovery, onboarding,
   controller or launch paths. Other Majors need an owner decision (fix or
   release note).
4. At least **95 %** of executed cases pass.
5. Every Fail has a bug report with logs attached, and every waiver is
   written in the table below.

| Platform | Tester | Date | Executed | Pass | Fail | Blockers | Majors | Sign-off |
|---|---|---|---|---|---|---|---|---|
| Desktop | | | | | | | | [ ] |
| BC-250 | | | | | | | | [ ] |
| Steam Deck | | | | | | | | [ ] |
| Generic PC | | | | | | | | [ ] |

Waivers (bug, reason, owner):

-
