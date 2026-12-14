# Known issues

Found in UAT and not fixed yet. Newest first.

## Live installer: restart after installing waits 1 min 30 s (2026-12-14, BC-250)

Restarting from the live installer's "Installation complete" screen stops for
the full systemd default (90 s) on "A stop job is running for Session 3" (and
a second session, 320).

- Session 3 is the installer's own seat0 session on tty1
  (`mudos-live-installer.service` → `mudos-installer-session` → Gamescope →
  `mudos-installer-ui`). Something in it does not exit on SIGTERM: likely
  Gamescope or the installer UI's GLib loop / SDL gamepad thread.
- Session 320 was probably the UAT SSH session (`root@` over the dev-SSH
  image), which had background probes running on the console. It may not
  happen on an ordinary install.

To look at: reproduce without SSH; `systemd-cgls` the session scope before
restarting to see what is left; then give the installer a clean exit on
SIGTERM (stop the gamepad thread, quit the main loop) and/or a short
`TimeoutStopSec` on `mudos-live-installer.service`. The "Restart" action could
also stop the installer service itself before asking for the reboot.
