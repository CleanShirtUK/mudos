# On-disk installer

Fresh Mudos installations on UEFI create a 24 GiB recovery partition on the
system disk. The installer needs a disk of at least 48 GiB. The recovery
partition stays unmounted during normal use and is hidden from game storage.
Existing installations keep their current layout when updated.

**System › Show advanced settings › Reset › Factory restore** restarts into
the on-disk installer on installations with the updated recovery installer.
Its welcome screen can restart the console without erasing anything. Confirm
the reinstall there to verify the image and replace the system and local
player data. The console can do this offline. The installer can select only
the disk it booted from and keeps that disk's recovery partition intact.

**Reset Mudos** clears console settings and starts setup again. Games and
local saves stay. Factory restore on installations without a safe on-disk
installer clears local user data in place and starts setup again.

## Limine boot-entry fix and factory reset guard

An on-disk reinstall creates a new Btrfs root UUID and extracts the clean
root and ESP payloads. Older captured installers restored the ESP's Limine
entries with the old root UUID. Even after retargeting `/etc/default/limine`
and `/etc/kernel/cmdline`, `limine-update` could append new entries under the
fresh machine ID and leave the old default entry pointing at the previous
filesystem. The console then stopped in emergency mode waiting for the old
UUID.

`f250f57` adds `retarget_boot_entries(esp, root_uuid)` to
`builds/common/mudos-live-installer`. It rewrites `root=UUID=…` references in
the ESP's `limine.conf`, `limine/limine.conf` and `EFI/limine/limine.conf`
immediately after restoring the payload and staging EFI, then again after
`limine-update` before sync. This fixes the restored default as well as the
newly generated entries.

The on-disk installer was captured from the installing ISO, so updating the
running Mudos system alone does not fix a previously captured installer.
`42b518b` adds the `/usr/lib/mudos/recovery-boot-safe` marker (containing
`retarget_boot_entries`) alongside `recovery-installed` when a fresh ISO
captures recovery media or when the fixed installer reinstalls a system.
`system/lib/mudos-reset` checks both files through `use_on_disk_installer()`
before dispatching `mudos-recovery boot` for a factory reset.

With the reset guard installed, consoles lacking either marker use the
in-place factory erase: stop the session, terminate the user, clear the
console home and repopulate it from `/etc/skel`, clear Wi-Fi credentials,
Bluetooth pairings, remote access, update-channel preferences and time zone,
and restart into setup. The guard applies even when recovery media is present
and the UI still offers **Restart into installer**. The fixed recovery
reinstall path is available on fresh installations from ISOs with both
changes. Both factory restore paths remove local player data.

## Update the installer

Use a clean installation of the desired image on a spare disk or VM. As
root, use `/usr/lib/mudos/mudos-recovery list` to find its image version and
`/usr/lib/mudos/mudos-recovery export VERSION /path/to/new-bundle` to copy it
to a new directory. Import that directory on the receiving console with
`/usr/lib/mudos/mudos-recovery import /path/to/bundle VERSION`. Use a version
name distinct from any already on the receiving console.

Only import bundles from a trusted Mudos installation with the same
hardware profile. The manifest checks transfer integrity. A successful
import makes the new image current and keeps the two most recently
installed previous images once available. Each has its own boot files,
installer environment and complete system image. A fresh installation starts
with one version. A failed import leaves the current and previous versions
available.

`/usr/lib/mudos/mudos-recovery boot VERSION` starts a retained image once.
If the installed system cannot start and the firmware offers boot from
file, select `EFI/mudos/installer.efi` on the Mudos EFI partition. Importing
an image and starting Factory restore both stage the current version there.
