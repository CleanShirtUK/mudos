# BC-250 tools: inventory, and where each comes from

Inventoried on `lulu` (CachyOS, kernel 7.3.7-2.478-cachyos-bc250) on 2026-12-13.
"Repo" means one of the repos the ISO build configures: Arch, CachyOS, and
`bc250-cachyos` (MastaG's kernel/Mesa repo).

## Inventory

| Tool | On lulu | Owner | Repo? | What the console needs it for | Problems |
|---|---|---|---|---|---|
| `bc250-fancurve` | `/usr/local/bin/bc250-fancurve` + `/etc/systemd/system/bc250-fancurve.service` | none (toolkit copy) | no | the fan curve; the Fan Curve preset in BC-250 Hardware | Hard-coded curve: ignores `/etc/bc250-fancurve.conf`, so the Quiet, Balanced and Performance presets all ran the same curve. Logs `gpu=0C`, because amdgpu `edge` reads 0 on this SoC. **Fixed: Mudos-owned `builds/bc250/bc250-fancurve`.** |
| `bc250-trial-check` | not present | none | no | rolling back an interrupted CU or OC trial at boot | `bc250.py` arms `bc250-trial.json`, but nothing read it at boot: a hang mid-trial re-applied the risky mask or overclock on the next boot. **New: `builds/bc250/bc250-trial-check` + `.service`.** |
| `bc250-cu-live-manager` | `/usr/local/bin/bc250-cu-live-manager` (5214-line bash, "CachyOS BC250 Toolkit") + `/etc/systemd/system/bc250-cu-live-manager.service` (oneshot, `RemainAfterExit=yes`) | none | no | CU unlock: the WGP masks in `/etc/bc250-cu-live-manager.conf` | Needs `umr` (below). Upstream is a menu-driven setup script; the unit runs it as `--yes apply-service`. |
| `bc250-smu-oc` | pipx venv **in `/home/josh/.local/share/pipx/venvs/bc250-smu-oc`**; unit `/etc/systemd/system/bc250-smu-oc.service` | none | no | CPU SMU overclock from `/etc/bc250-smu-oc.conf` (`[overclock] frequency/scale/max_temperature`) | `ExecStart` hard-codes `/home/josh/...` **and** `lib/python3.14/site-packages/bc250_apply.py`: a fresh install has no `/home/josh`, and the next Python minor update breaks it. No `Type=oneshot`/`RemainAfterExit`, so it shows `inactive (dead)` after every boot. Source: `bc250_smu_oc` 0.1.0, MIT, "bc250-collective" (`~/.cache/bc250-toolkit/bc250_smu_oc`). Stdlib only (`ctypes`, `fcntl`, `struct`, `configparser`); no third-party deps. |
| `cyan-skillfish-governor-smu` | pacman 0.4.12-1, **"Unknown Packager"** (local makepkg) | pacman | **no** | GPU clock governor (`[frequency-range]`, `[temperature]`) | Not in any repo. Files: `/usr/bin/cyan-skillfish-governor-smu`, `/usr/bin/cyan-skillfish-performance-mode`, `config.toml`, the unit, the D-Bus policy, LICENSE. |
| `umr` | pacman 1.0.11-1, "Unknown Packager" (AUR build) | pacman | **no** | `bc250-cu-live-manager` reads and writes `mmSPI_PG_ENABLE_STATIC_WGP_MASK` / `mmRLC_PG_ALWAYS_ON_WGP_MASK` with it | **Was listed in `builds/bc250/packages.x86_64`, so mkarchiso pacstrap would abort.** Removed from the list (this branch). |
| `memtest_vulkan` | pacman 0.5.0-1.1 | pacman | **yes** (`extra`, `cachyos-extra-v3`) | headless GPU load for the CU and OC stress tests | The old note wrongly said it was unpackaged. Now in `packages.x86_64`. |
| `bc250-efi-core-unlock` | source only, `~/.cache/bc250-toolkit/bc250-efi-core-unlock` | none | no | not used by Mudos | Replaced by Mudos's own `coreunlock` (below). |

## What this branch already does

* `builds/bc250/bc250-fancurve`: reads `CURVE`, `HYSTERESIS_SEC` and `EMERGENCY_TEMP` from `/etc/bc250-fancurve.conf` and interpolates the curve linearly.
  * The config is parsed, never sourced. A bad value falls back to the built-in balanced curve, and the emergency temperature is clamped to 60–95 °C.
  * The control temperature is `max(Tctl, amdgpu edge if > 0)`.
  * The previous fail-safes are kept: 255 at start, hold → 175 → 210 → 255 on invalid Tctl, 255 at or above the emergency temperature, and firmware control on exit.
  * Tested dry-run on lulu against live sensors, and against a fake hwmon tree for interpolation, emergency, invalid-sensor escalation, hysteresis, bad config and a code-injection attempt.
* `builds/bc250/bc250-trial-check` + `.service`: a oneshot before the three tuning units.
  * It validates the user-owned marker: a regular file (not a symlink), owned by `mudos`, at most 4 KiB, with values in mudos-helper's ranges; otherwise it uses the safe defaults.
  * It writes the configs directly; a `systemctl restart` of units ordered after it would deadlock.
  * It records the rollback in `/var/lib/mudos/bc250-rollback.json` and removes the marker.
* `builds/bc250/bc250-smu-oc-oneshot.conf`: drop-in giving `Type=oneshot` + `RemainAfterExit=yes`.
* `setup-bc250.sh` installs all three. The toolkit's `/usr/local/bin/bc250-fancurve` is moved aside to `.toolkit`.

## Where each tool comes from now (2026-12-14)

| Tool | Shipped as | Source and licence |
|---|---|---|
| `umr` 1.0.11-2 | `[mudos-bc250]` package | AUR PKGBUILD, built with `UMR_NO_LLVM=ON` (an LLVM update cannot break it; the console never disassembles shaders). MIT. |
| `cyan-skillfish-governor-smu` 0.4.15-1 | `[mudos-bc250]` package | AUR PKGBUILD unchanged (filippor/cyan-skillfish-governor `v0.4.15`). MIT. |
| CU unlock | `builds/bc250/bc250-cu-apply` + `bc250-cu-apply.service` | **Mudos's own** (~250 lines of Python). `bc250-cu-live-manager` (WinnieLV) has **no licence**, so it is not redistributed. Same register procedure through `umr`: `mmCC_GC_SHADER_ARRAY_CONFIG` = 0 (global, then per shader array), `mmSPI_PG_ENABLE_STATIC_WGP_MASK` per array, `mmRLC_PG_ALWAYS_ON_WGP_MASK` = union (a failed write is an error). Same config file (`/etc/bc250-cu-live-manager.conf`). The factory's own masks differ from board to board: they are read from the harvest bits (16 and up) of `mmCC_GC_SHADER_ARRAY_CONFIG` before those are cleared, and kept in `/var/lib/mudos/bc250-factory-wgp.json`. `BC250_WGP_MASKS=stock` (and the old default, `0x07` in all four) means those; at start-up stock is not written. |
| `bc250_smu_oc` | vendored in `builds/bc250/vendor/bc250_smu_oc` (commit `17294cb`), installed to `/usr/lib/bc250-smu-oc` with `bc250-smu-oc.service` | bc250-collective, MIT. Newer than lulu's copy: SMU mailbox calls hold the transport's transaction lock. Runs only when `/etc/bc250-smu-oc.conf` exists. |

`[mudos-bc250]` is a GitHub release (`bc250-repo`) of this repository, built by
`builds/bc250/pkgs/build-repo.sh --publish` on an up-to-date CachyOS machine.
Like `[bc250-cachyos]`, it is unsigned (`SigLevel = Optional TrustAll`): the
trust is GitHub's HTTPS and write access to this repository. Signing with a
Mudos key is still to do. The updater and USB Creator only take `v*` tags as
releases, so the repository's release is never offered as one.

**Defaults are stock now:** a fresh install has the cores its factory left on (`stock`) and no
`/etc/bc250-smu-oc.conf`; *Reset to safe settings* and `bc250-trial-check`'s
fallback go back to that. (They used to say `0x0f`, 32 cores, which would have
unlocked untested cores on every fresh install once an applier was present.)

**Existing installs:** `setup-bc250.sh` (run by every Mudos update) adds
`[mudos-bc250]` to `/etc/pacman.conf`, installs both packages, and puts the
toolkit's `bc250-cu-live-manager.service` aside (`.toolkit`).

## The spare CPU cores (2026-12-15)

| Piece | Shipped as | Source and licence |
|---|---|---|
| `mudos-coreunlock.efi` | `builds/bc250/coreunlock/` (source, Makefile, and the built 3 KB file, committed: the image build has no Windows-target linker; `make check` proves it rebuilds byte for byte with clang + lld) | **Mudos's own** C. The unlock is rw-r-r-0644's `bc250-core-unlock` (MIT, commit 569785a): queue 3 message 0x98 writing 0xFF to the core presence mask, then a warm reset. Running first in BootOrder follows Hexxeh's `bc250-efi-core-unlock` (MIT, 671936b), but Mudos does not use its SMU exploit or SMU firmware patches (BIOS 3 only, per bc250-smu-unlock's README), and keeps the refusal of a mask other than 0x77 that its commit 234e8fa removed. |
| `efi/` headers | `builds/bc250/coreunlock/efi/` | yoppeh/efi (MIT, 761b114), LICENSE kept. |
| `bc250-cores` | `/usr/lib/mudos/bc250-cores`, `bc250-cores-confirm.{service,timer}`, `99-mudos-bc250-cores.hook` | Mudos's own: installs the program and its boot entry (first in BootOrder; re-pinned after Limine updates and at every start), and changes its firmware variable. |

The way back: a firmware variable counts unconfirmed eight-core starts. A
start that never finishes (the player turns the console off) leaves the cores
off at the next start, and the console opens recovery with **Reset to stock
performance** or **Try 8 cores again**. Not yet run on the hardware.
