# On-disk installer

Fresh Mudos installations on UEFI create a 24 GiB recovery partition on the
system disk. The installer needs a disk of at least 48 GiB. The recovery
partition stays unmounted during normal use and is hidden from game storage.
Existing installations keep their current layout when updated.

**System › Reset › Factory restore** restarts into the on-disk installer.
Its welcome screen can restart the console without erasing anything. Confirm
the reinstall there to verify the image and replace the system and local
player data. The console can do this offline. The installer can select only
the disk it booted from and keeps that disk's recovery partition intact.

**Reset Mudos** clears console settings and starts setup again. Games and
local saves stay. Installations made with older images still have the
original data-clearing Factory restore.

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
