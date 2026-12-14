# Known issues

Found in UAT and not fixed yet. Newest first.

## BC-250 guided tuning: the "36 cores" step is 32 (2026-12-14, BC-250)

`CU_LADDER` in `daemon/mudosd/hardware/bc250.py` gives 36 CUs as
`0x17,0x17,0x17,0x17`. 0x17 has four bits set: four WGPs, 8 CUs per shader
array, 32 in all, the same count as the step before. On the console
bc250-cu-apply reported "32 of 40 CUs active (0x17,...)" for the guide's 36
step. Not unsafe (what passes is what was tested), but the guide tests 32
twice, and if "36" passes and 40 fails the console shows 36 while running 32.

Fix: 36 = two arrays at five WGPs and two at four, `0x1f,0x1f,0x0f,0x0f`
(10+10+8+8). Add a test that every ladder entry's label equals
`count_cus_from_wgp_mask(mask)`, which would have caught it.

Otherwise the core unlock (Mudos's own bc250-cu-apply through umr) worked on
real hardware for the first time here: 24 → 32 applied live, register writes
accepted.

## BC-250 guided tuning: wants a real progress bar; the 24-core step (2026-12-14, BC-250)

Two requests from the first run of Bc250GuidePage, not bugs:

- **Progress bar.** A running test shows its progress only as "NN%" in the
  detail of the "Stop the test" row. Wanted: a proper bar (ProgressStrip) for
  the step and the whole guide, ideally with time left (4 × 60 s cores +
  3 × 90 s speeds ≈ 8½ minutes).
- **The 24-core step.** The cores step runs 60 s at 24, 32, 36 and 40 CUs. 24
  is stock, so that minute only shows the board is sound before anything is
  unlocked. Probably unneeded: start at 32 (a failure there falls back to 24
  anyway), saving a minute. Keep it only if a stock baseline is wanted to tell
  "this board is unstable" from "this unlock is unstable": if so, say that in
  the step's text, or make it a short (15-20 s) check.

## Onboarding: Lossless Scaling "not in your Steam library" (2026-12-14, BC-250)

Signed in to Steam in onboarding, the frame generation step says Lossless
Scaling is not in the Steam library, though it is.

Cause: the first-setup change (76479da). Until onboarding is over the library
is *held*: sign-ins are recorded but no store catalogue is read, so the
library database is empty when the step runs (checked on the console: no
games at all). `framegen.py` decides ownership with
`ctx.db.game("steam:993090")` (`rpc_status` and `rpc_install`), which is
always missing during onboarding now.

Fix options, not done yet:
- ask Steam about that one app while held (an ownership check for 993090
  through the Steam provider / Aurelia) instead of the library database;
- or, while the library is held, word the step as "we will check once your
  library is set up" and offer frame generation again after the library build
  (e.g. on LibrarySetupPage's "All set", or a reminder on Home).
The first keeps onboarding as it was; it needs a cheap single-app query.

## Steam client sign-in: window hidden behind the launch screen (2026-12-14, BC-250) — fixed in 9c2d889

The hidden client's sign-in sat on "Starting Steam Linux Runtime…" for good.
The shell never treats the Valve client's own windows as the game's, and Steam
tags them `STEAM_GAME 769` itself, so the sign-in window never got focus and
the launch cover stayed up. ("Starting Steam Linux Runtime" is chosen from the
client's pressure-vessel processes, which live as long as the client does.)
Fixed in the shell (`system:steam-client` uses app id 769 and the client's
windows count as its own); not yet in an image. Worked round on the UAT
console by tagging the windows by hand. Still to do: don't pick the
"Steam Linux Runtime" launch text for the client's own sign-in.

## Live installer: restart after installing waits 1 min 30 s (2026-12-14, BC-250)

Restarting from the live installer's "Installation complete" screen stops for
the full systemd default (90 s) on "A stop job is running for Session 3" (and
a second session, 30).

- Session 3 is the installer's own seat0 session on tty1
  (`mudos-live-installer.service` → `mudos-installer-session` → Gamescope →
  `mudos-installer-ui`). Something in it does not exit on SIGTERM: likely
  Gamescope or the installer UI's GLib loop / SDL gamepad thread.
- Session 30 was probably the UAT SSH session (`root@` over the dev-SSH
  image), which had background probes running on the console. It may not
  happen on an ordinary install.

To look at: reproduce without SSH; `systemd-cgls` the session scope before
restarting to see what is left; then give the installer a clean exit on
SIGTERM (stop the gamepad thread, quit the main loop) and/or a short
`TimeoutStopSec` on `mudos-live-installer.service`. The "Restart" action could
also stop the installer service itself before asking for the reboot.
