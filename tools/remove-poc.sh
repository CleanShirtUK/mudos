#!/usr/bin/env bash
# One-off: remove the proof-of-concept ("lulu") installation from a box.
# Leaves hardware tuning (fan curve, SMU overclock, CU manager, governor) alone.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }

units=$(systemctl list-unit-files --no-legend 'lulu*' 'mudos-recovery*' 'mudos-startup-surface*' | awk '{print $1}' || true)
for unit in $units; do
    systemctl disable --now "$unit" 2>/dev/null || true
done
systemctl stop 'lulu-session@*.service' 'lulu-osk@*.service' 2>/dev/null || true

rm -rf /opt/lulu /etc/lulu
rm -rf /etc/systemd/system/lulu* /etc/systemd/system/mudos-recovery*.service \
      /etc/systemd/system/mudos-startup-surface.service \
      /etc/systemd/system/multi-user.target.wants/lulu* \
      /etc/systemd/system/multi-user.target.wants/mudos-recovery.service
rm -rf /etc/systemd/system/lulu* /etc/systemd/system/plymouth-quit.service.d/mudos-handoff.conf \
       /etc/systemd/system/inputplumber.service.d/lulu.conf \
       /etc/systemd/user/gamescope-session.service.d/10-lulu-wayland-environment.conf
rm -f /etc/polkit-1/rules.d/*lulu* /etc/udev/rules.d/*lulu* /etc/pam.d/lulu-session \
      /etc/tmpfiles.d/lulu.conf /etc/inputplumber/devices.d/lulu-composite.yaml \
      /etc/avahi/services/mudos-http.service /etc/ld.so.conf.d/lulu-bluezqt.conf \
      /etc/ssh/sshd_config.d/50-deny-lulu.conf /etc/pacman.d/hooks/99-mudos-limine-config.hook \
      /etc/fstab.pre-mudos-steam /usr/local/bin/mudos-vpad
# Keep the developer's sudo access, under an honest name.
if [[ -f /etc/sudoers.d/90-josh-lulu ]]; then
    mv /etc/sudoers.d/90-josh-lulu /etc/sudoers.d/90-josh
fi
if [[ -f /etc/systemd/resolved.conf.d/50-lulu-avahi.conf ]]; then
    mv /etc/systemd/resolved.conf.d/50-lulu-avahi.conf /etc/systemd/resolved.conf.d/50-mudos-avahi.conf
fi
ldconfig
if id lulu >/dev/null 2>&1; then
    pkill -KILL -u lulu 2>/dev/null || true
    loginctl terminate-user lulu 2>/dev/null || true
    sleep 1
    userdel --remove lulu
fi
systemctl daemon-reload
udevadm control --reload
echo "proof of concept removed"
