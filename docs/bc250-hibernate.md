# BC-250 Experimental Hibernate & USB Controller Wake

The AMD BC-250 (Cyan Skillfish) cannot reliably wake from ACPI `s2idle` / sleep.
Mudos keeps `AllowSuspend=no` permanently and provides **hibernate-only**
(`systemd-hibernate`, `HibernateMode=shutdown`) as an **opt-in, experimental**
feature in **Settings › BC-250 hardware**.

## Requirements & Safety

- **BIOS version:** Checks `/sys/class/dmi/id/bios_version` (`P3.*` expected).
  Before enabling, backs up `AmdSetup-*` from `efivarfs` to
  `/var/lib/mudos/bc250-bios-before.bin` (`0600`). **Restore BIOS setting**
  reverts it if needed.
- **Disk swap:** Requires a disk swapfile (`/swap/mudos-hibernate.swap`) sized
  for RAM (`MemTotal + 2 GiB` free space checked before creation).
- **Save flushing:** Before calling `systemctl hibernate`, `mudosd` flushes
  pending saves and calls `sync`.
- **Automatic recovery:**
  - `bc250-hibernate prepare` writes `/var/lib/mudos/bc250-hibernate-attempt`.
  - A clean wake runs `bc250-hibernate resume`, clears the marker, and restarts
    `bc250-fancurve`, `bc250-cu-apply`, and `bc250-smu-oc`.
  - If a normal boot finds the marker (hang or power cut),
    `bc250-hibernate check-boot` disables hibernate, discards the stale swap
    resume signature, and records `/var/lib/mudos/bc250-hibernate-failed.json`.
- **Safe boot entry:** When `/boot/limine.conf` exists, enabling adds a
  **Mudos (Safe Boot — skip resume)** entry with
  `noresume module_blacklist=bc250_pm,gfxcsb`.
- **Manual power cut:** Because a board hang can still happen, cutting power by
  hand may be necessary; saves are flushed beforehand.

## Controller Wake

- **Supported:** Wired USB controllers and 2.4 GHz USB wireless receivers
  (Xbox wireless adapter, 8BitDo, Steam Controller dongle, USB keyboard/mouse)
  plugged into the **blue USB 3.0 ports**, when **Wake with USB controller** is
  turned on (`90-mudos-bc250-usb-wake.rules` + ACPI `XHC*` wakeup).
- **Not supported:** **Bluetooth controllers cannot wake the BC-250** due to
  platform firmware limits.
