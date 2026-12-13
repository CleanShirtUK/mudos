# BC-250 tools outside the package repos: inventory and vendor plan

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
| `bc250-efi-core-unlock` | source only, `~/.cache/bc250-toolkit/bc250-efi-core-unlock` | none | no | not used by Mudos | Out of scope. |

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

## Plan for the rest (needs a Mudos/BC-250 pacman repo)

Until there is a repo, the ISO can't pacstrap these tools, and a fresh BC-250 install has no CU unlock, no SMU overclock and no GPU governor. The BC-250 Hardware page shows them as missing. Proposed order:

1. **Create `[mudos-bc250]`** (GitHub Releases, like `bc250-cachyos`), signed with a Mudos key rather than `SigLevel = Optional TrustAll`. Add it to `builds/bc250/pacman.extra.conf`.
2. **`cyan-skillfish-governor-smu`**: rebuild the existing PKGBUILD in CI and publish 0.4.12-1 unchanged. Add it back to `packages.x86_64`.
3. **`umr`**: package the AUR PKGBUILD (1.0.11) in the same repo. Add it back.
4. **`bc250-smu-oc`**: a PKGBUILD that installs the stdlib-only source to `/usr/lib/bc250-smu-oc/`, with no venv or pipx.
   * Ship the unit with `ExecStart=/usr/bin/python3 /usr/lib/bc250-smu-oc/bc250_apply.py --apply /etc/bc250-smu-oc.conf`, `Type=oneshot`, `RemainAfterExit=yes`.
   * This removes both the `/home/josh` dependency and the `python3.14` path. MIT licence: keep `LICENSE`.
5. **`bc250-cu-live-manager`**: package the toolkit script and its unit as is, `depends=(umr bash)`. In the longer term, move the "apply saved masks" part into `/usr/lib/mudos` (about 300 lines) and drop the 5k-line menu tool.
6. When 2–5 are in the repo, list them in `packages.x86_64`. `setup-bc250.sh` then enables them (it already enables whatever is installed).
7. **Migrating existing installs (lulu):** after the packages exist:
   * `pacman -S bc250-smu-oc`, then `rm /etc/systemd/system/bc250-smu-oc.service`; the package unit takes over.
   * Remove the pipx venv from `/home/josh`.
   * Run `setup-bc250.sh` again to pick up the fan curve and trial-check.
