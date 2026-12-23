# Mudos OS builds

The three full-distribution targets use CachyOS and share the `mudosd` Python service, Qt Quick shell, recipe set and live installer.

| Profile | Hardware and profile differences |
| --- | --- |
| `pc` | Generic x86-64 PC, AMD/Intel/NVIDIA graphics and standard CachyOS kernel. |
| `handheld` | Steam Deck LCD/OLED, CachyOS deckify kernel, InputPlumber, Jupiter hardware/fan support, display orientation, refresh, brightness and power settings. |
| `bc250` | ASRock BC-250 kernel and emulator repos, Cyan Skillfish GPU governor, vendored SMU tooling, `umr`, fan presets, core-unlock/trial and stress-test support. |

## ISO build and release flow

`build-iso.sh` stages the shared `common/` archiso profile with the selected target's package list and extra repositories. It creates the live image's boot configuration, installer units, profile defaults and `/opt/mudos-src` source bundle. The `--prepare-only` flag stages without invoking `mkarchiso` and is suitable for profile inspection without building an image.

```sh
./builds/build-iso.sh pc --prepare-only
sudo ./builds/build-iso.sh pc --version v1.0.0
sudo ./builds/build-iso.sh handheld --version v1.0.0
sudo ./builds/build-iso.sh bc250 --version v1.0.0
```

Build on an Arch/CachyOS host with `archiso` installed. The images are written to `dist/` by default. `--out` and `--work` select output and staging locations. BC-250 builds configure the required community package repositories and the project's signed package repo from `bc250/pkgs/`. Builds from the dev branch include dev SSH (key-only root login, carried into the installed console) while `builds/common/dev-ssh-policy` says so, which it does until RC1; `--no-dev-ssh` leaves it out and `--dev-ssh` adds it to any build. Stable releases refuse an image with it.

`release.sh <tag> [--stable] [--notes FILE]` publishes all three images and checksums, plus the Mudos Desktop tarball and checksum. It extracts the `.mudos-release` marker from each image and rejects dirty builds, mixed commits, and development SSH images. Build all profiles from the same clean, tracked source commit and ensure that commit is present on the corresponding remote branch before publishing. The script tags and pushes the release commit, so reserve it for actual releases. Tags with `-dev.N` select prereleases and full-release tags require `--stable`.

## Live installation

`common/mudos-installer-ui` provides the GTK drive/network/confirmation flow. It invokes `common/mudos-live-installer` to build a fresh target. The installer checks the drive model and capacity, creates partitions, installs CachyOS packages using `pacstrap`, runs the appropriate target profile setup and `install.sh`, and installs Limine and firmware boot entries. `common/mudos-seed-apply` imports the optional USB `MUDOS-SEED` configuration on first boot.

The fresh installer is whole-drive only. A dedicated dual-boot installation flow is under development.

### USB seed handoff

Mudos Desktop's USB Stick Creator can append the FAT32 partition `MUDOS-SEED` to the flashed ISO. With account pre-seeding enabled, it contains two files.

| USB file | Contents | Installed path |
| --- | --- | --- |
| `mudos-seed.json` | Portable seed (version, build, Wi-Fi, time zone, appearance, defaults and `accountsOneTime`). With no encrypted bundle, also carries keys and servers. | `/etc/mudos/seed.json` |
| `mudos-accounts.enc` | Six-digit PIN-encrypted store/social account files, optional launcher runtime credentials and secret settings (metadata, RomM, RetroAchievements, Home Saves). | `/etc/mudos/accounts.enc` |

`common/mudos-live-installer` mounts the seed read-only and copies each present file into the target with mode `0600`. If `accountsOneTime` is true and the bundle has been copied, it attempts a read-write remount and unlinks `mudos-accounts.enc` from the stick. The readable JSON stays available for unattended setup.

`common/mudos-seed-apply` runs on first boot. It hands the encrypted file to the `mudos` user as `~/.config/mudos/seed/accounts.enc` with mode `0600`, using owned-directory and no-follow checks. It writes `/var/lib/mudos/seed-accounts-handed-over` and removes the root-owned `/etc/mudos/accounts.enc`. The stamp prevents a still-inserted USB from reimporting accounts after unlock. The plaintext settings are applied through `seed.applyFile`, using a private temporary file for the daemon and applying Wi-Fi and appearance as part of first-boot preparation. On success the applier removes the installed plaintext seed and records `/var/lib/mudos/seed-applied`. The daemon handles the PIN and deletes the encrypted copy after unlock. See [daemon seed handling](../daemon/README.md#account-seeding-and-sign-in).

## Disk layout and F23 on-disk recovery

The installer requires at least 48 GiB and creates a GPT drive layout:

| Partition | Format / mount | Use |
| --- | --- | --- |
| `MUDOS-ESP` | 4 GiB FAT32, `/boot` | EFI system partition, Limine, boot files and recovery EFI stub. |
| `MUDOS-ROOT` | Btrfs | System and home subvolumes. |
| `MUDOS-RECOVERY` | 24 GiB ext4 | On-disk offline installer and verified clean-system payload. Not mounted by the running system's fstab. |

The root partition's subvolumes use `noatime,compress=zstd:1,space_cache=v2`:

| Subvolume | Mount | Purpose |
| --- | --- | --- |
| `@` | `/` | System files, Snapper's root snapshots. |
| `@home` | `/home` | Personal games, saves and config, outside root snapshots. |
| `@log` | `/var/log` | Logs kept separately. |
| `@cache` | `/var/cache` | Package/cache storage. |
| `@tmp` | `/var/tmp` | Temporary data. |
| `@swap` | `/swap` | NOCOW uncompressed swapfile, excluded from root snapshots. |

`common/mudos_recovery_media.py` builds the F23 offline recovery bundle before applying the USB seed. It records checksummed system/boot payloads and hardware profile, stages the recovery EFI boot file and keeps a limited number of recovery versions. On-disk reinstall validates the exact device and version and ensures the target partitions are unmounted. It recreates the installation's root filesystem and restores the archived clean system while preserving the recovery partition. The recovery menu hands the player to the installer for confirmation. See [F23 implementation notes](../docs/on-disk-recovery.md).

`common/mudos-live-installer` now calls `retarget_boot_entries()` after extracting the clean system and staging its EFI files, then again after `limine-update`. It replaces `root=UUID=…` references in `limine.conf`, `limine/limine.conf` and `EFI/limine/limine.conf` on the ESP with the new root UUID. This also fixes restored default entries that could otherwise refer to the old filesystem after a new machine ID causes Limine to add entries. The installer writes `/usr/lib/mudos/recovery-boot-safe` alongside `/usr/lib/mudos/recovery-installed` on fresh installations with recovery and on reinstalls. `system/lib/mudos-reset` permits automatic factory-restore handoff only when both markers exist. Updated systems installed from older ISOs erase local data in place and restart into setup, including those with an older captured recovery installer. See [on-disk installer](../docs/on-disk-recovery.md).

## Boot, updates and snapshots

- `install.sh` sets Limine `timeout: 1` and `quiet: yes` so the boot menu can still be entered with a key during startup. `limine-mkinitcpio-hook` manages boot entries. `limine-snapper-sync` publishes Snapper snapshot entries for earlier system starts.
- `system/lib/mudos-session` launches Gamescope and the shell, tracks startup progress and participates in startup/update trials. `mudos-recovery.service` can run `mudos-shell --recovery` directly if the normal session repeatedly fails. `mudos-session-failed.service` hands off to the on-disk installer where available or to the fallback screen/text console.
- `daemon/mudosd/updates.py` exposes separate update operations. `mudos-update@mudos.service` applies the latest selected Mudos release and pinned tools. `mudos-update@system.service` updates OS packages. Each takes a pre-update Snapper snapshot; the system update also verifies graphics runtime dependencies and attempts package rollback on failure. The old combined unit remains for compatibility.
- A trial boot can return to the standard option if the updated kernel fails to reach Home. A snapshot boot is temporary until the user chooses to restore it permanently. The daemon and helper validate that snapshot before promoting it.
- `install.sh` enables `snapper-cleanup.timer` and `paccache.timer`, with `system/systemd/system/paccache-mudos.conf` retaining two package versions to support graphics rollback.

## Systemd and Polkit security model

The console user `mudos` runs the shell and `mudosd` without root privileges. System services manage privileged network, Bluetooth and power operations. `system/polkit-1/rules.d/50-mudos.rules` gates requests to selected actions and unit names/verbs. For privileged console unit requests it calls root-owned `system/lib/mudos-polkit-caller`, which checks exact cgroup paths and genuine console session provenance (including the PAM service and systemd unit leader). Game scopes and unrelated user processes do not inherit those unit permissions.

`mudos-helper@.service` calls `system/lib/mudos-helper` with a bounded action string. The helper validates permitted arguments for boot selection, snapshot restore, hardware operations and other system tasks. Root-only update work is scoped to the `mudos-update@` units. Preserve both the caller checks and the helper's allow-list when adding a privileged operation.

Refer to [daemon](../daemon/README.md), [shell](../shell/README.md) and [the installation guide](../docs-site/getting-started/install.md) for the corresponding component and player flows.
