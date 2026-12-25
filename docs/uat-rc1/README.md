# Mudos RC1 — User Acceptance Testing

End-to-end tester scripts for the first release candidate, one per platform.
Every case has an ID, preconditions, numbered steps, pass/fail criteria and a
result line. Work through a script top to bottom: later cases assume earlier
ones passed (for example, store cases assume onboarding is done).

| Script | Platform | Install path under test |
|---|---|---|
| [uat-desktop.md](uat-desktop.md) | Mudos Desktop on a Linux PC (CachyOS) | Update the existing Desktop install, launcher, USB Stick Creator |
| [uat-bc250.md](uat-bc250.md) | ASRock BC-250 | **Update Mudos** to the RC before factory restore from **System › Advanced › Reset**; verify the build again after restore |
| [uat-steam-deck.md](uat-steam-deck.md) | Steam Deck (LCD or OLED) | USB stick from Mudos Desktop, full-disk (erase) install |
| [uat-generic-pc.md](uat-generic-pc.md) | Generic desktop PC (AMD / Intel / NVIDIA) | USB stick from Mudos Desktop, **Install alongside existing OS** next to CachyOS |

## Build under test

| Item | Value |
|---|---|
| Release | `v2026.12.25-dev.12` (Dev channel pre-release) — record the exact tag you used |
| Images | Fresh `mudos-pc-*.iso`, `mudos-handheld-*.iso`, `mudos-bc250-*.iso` built from `9cc8425e` or newer |
| Desktop | `mudos-desktop-v2026.12.25-dev.12` bundle, or `./desktop/install-desktop.sh --user` from the same commit |
| Commit | `9cc8425e` or newer. Check **System › Console › About this console › Version**. Match the build to the commit in the release notes. |

For this pass, use `v2026.12.25-dev.12` (`9cc8425e`) or newer. Build Desktop and
all fresh test ISOs from the same commit. Record the actual tag, commit and
image. Fresh ISOs from `9cc8425e` or newer are
required to exercise both encrypted account seed copying and the fixed on-disk
Limine recovery reinstall. Updating an existing console leaves its captured
recovery installer at the version of its original ISO. Update older
installations to the RC before attempting factory restore so the in-place
erase guard is active.

**Seeded tests need an installer image built from `8f786cff` or newer** (B38).
Older images install a daemon that cuts the seeded Battle.net sign-in short, so
the runtime is signed out by its first start. The sign-ins a stick carries are
fine; the image on it is not: write the stick again with the new image. Updating
the console after its first Battle.net start is too late for that sign-in.

Record the actual release tag, commit and ISO for each
run, including any newer build used.

## Test matrix

Legend: ● full test on that platform · ○ smoke test only · — not applicable.

| Area | Desktop | BC-250 | Steam Deck | Generic PC |
|---|---|---|---|---|
| Install / restore path | ● update | ● factory restore | ● USB, erase disk | ● USB, alongside CachyOS |
| USB Stick Creator & PIN-encrypted `MUDOS-SEED` | ● | — | ● (copies and unlocks seed) | ● (copies and unlocks seed) |
| Live installer (Wi-Fi, OSK, drives) | — | — | ● | ● |
| Dual-boot partitioning & UEFI | — | — | — | ● |
| Onboarding | ● | ● | ● | ● |
| Hardware tuning | — | ● 8-core / 40-CU / fans | ● TDP / refresh / brightness | ○ GPU / Vulkan sanity |
| Controllers & multi-controller | ○ | ● | ● built-in + external | ● |
| Steam (two QR approvals on console), Epic, GOG | ● | ● | ● | ● |
| Game Pass, EA, Ubisoft, Battle.net | ● sign-in windows (DSK-04) | ● | ● | ● |
| Stores without a network; clock kept by itself | — | ● clock after an update (BC-02) | ● SD-24 | — |
| Ubisoft Connect signed in from a fresh stick | ● left-off message (DSK-25) | — | — | ● PC-28 |
| Your games (games you bring: upload, USB, installer, Lutris) | — | ● | — | — |
| Safety guards (early quit, moves, uninstall saves, other systems' disks) | — | ● | — | ● storage |
| Firewall and service crash recovery | — | ● | — | — |
| Emulation & native ports | ● | ● | ● | ○ |
| Kyty (PS5) | — | ● | — | — |
| Community clients (ReSkate, Northstar) | — | ● | — | ○ |
| Guide overlay, Controls, themes | ○ | ● | ● | ● |
| Ready to install search (`Y: Search`) | — | ● | ○ | ● |
| Mods (F9) & Steam Workshop | ● | ● | ○ | ○ |
| Companion pairing (QR + 6-char code) | — | ● | ● | ● |
| Updates (Mudos vs System) & snapshots | ● Desktop update | ● | ● | ● |
| Recovery & factory restore | — | ● | ● on-disk recovery | ○ |
| Saves on the console (Google Drive, SSH), Home Saves on Desktop | ○ | ● | ○ | ○ |
| Discord / Fluxer account seeding; Fluxer DMs | ● seed | ● DMs | ○ seed unlock | ○ seed unlock |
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
  Battle.net, Google (Drive), Discord, Fluxer, RetroAchievements (optional).
  Have Steam Guard on the phone ready for two independent QR approvals and
  an owned Steam game that requires Valve's DRM runtime.
- Keys: SteamGridDB API key, IGDB/Twitch client ID + secret, RomM server URL
  and API token (if testing RomM).
- An SSH server you control (for Saves over SSH) — any Linux box with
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
| Console (any) | **System › Advanced › Remote access › Save logs** writes a bundle you can copy off |

## Bug report template

Copy this for every failure, and put its ID in the result line's Notes.

```
ID:              (e.g. PC-07 / BUG-PC-3)
Build:           v2026.12.25-dev.12 · commit <from the release notes> · image <desktop|pc|handheld|bc250>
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

1. All cases are executed and have a result (Pass, Fail or Blocked with a bug,
   or **N/A** with a reason such as "no Battle.net account"). For cases
   covering several stores or optional variants, record results per store or
   variant in Notes and explain any N/A. Keep PINs, passwords, tokens and
   secret keys out of notes, screenshots and attached logs.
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

## Close-out

Once every UAT stick is made and no more will be written:

1. Close Mudos Desktop, and unset `MUDOS_UAT_KEEP_STAGED_SIGNINS` wherever it
   was set (the shell or launcher it was started from). While it is set, staged
   sign-ins stay on the PC unencrypted after every write.
2. Delete the staged sign-ins: `rm -rf ~/.cache/mudos/usb-staging`. Check with
   the owner first: writing another stick then needs every store signed in again.
3. Start Mudos Desktop normally and check that `usb-staging` is gone again after
   a stick is written or the app is closed.
