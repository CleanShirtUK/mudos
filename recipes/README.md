# Recipes

Recipes describe game sources, launch requirements, per-system setup and supported community additions. Keep provider behaviour in the daemon and represent game/system-specific configuration as data where possible. Most recipe types are TOML. Port setup is JSON, and Kyty defaults use the emulator's own file layout.

| Directory | Format and schema | Loader / example |
| --- | --- | --- |
| `systems/` | TOML: `id`, `title`, `released`, `libretro`, `extensions`, `aliases`, `[emulator]` (`core`, `flatpak`, `native`, `args`, `links`, config/firmware options), `[[bios]]` requirements, `firmware_dir`, `firmware_zip`. | `providers/emulation.py: load_systems()` / [switch.toml](systems/switch.toml) |
| `ports/` | TOML PC port adapters: `slug`, `exe` globs, optional `asset` regex, `layout`, `quit`, and `[[games]]` with `id`, `title`, `ids`, `files`, `args` (supports `{data}`). | `recipes.py: load_port_adapters()` / [relive.toml](ports/relive.toml) |
| `port-setup/` | JSON format 1: `slug`, `format`, optional `inputs`, `prepare` and `start` (program, args, environment, completion files as applicable). Mirrors upstream `recomplauncher.json` metadata for ports missing it. | `recipes.py: load_port_setups()` / [mario-kart-wii-compiled.json](port-setup/mario-kart-wii-compiled.json) |
| `community-clients/` | TOML: `id`, `name`, `summary`, `homepage`, `kind`, `replaces_vanilla`, optional notes, `[source]` GitHub `repo`, asset patterns, prerelease policy, `[install]` layout (`overlay` or `separate`), `[launch]` program/argument/env rewriting, `[[games]]` provider/app ID/title matches. | `community_clients.py` / [northstar.toml](community-clients/northstar.toml) |
| `flatpak/` | TOML curated free games: `id`, `title`, `description`, `[source] flatpak`, optional `[launch] args` and `[art]`. | `recipes.py: load_flatpaks()` / [xonotic.toml](flatpak/xonotic.toml) |
| `kyty/` | Per-title-ID directory containing default emulator files under `env/`, `menu/`, `present-mode/`, `vblank/`, `patches/`. | `KytyPs5Provider._seed_choices` / [Kyty README](kyty/README.md) |

## Layering

`daemon/mudosd/recipes.py:recipe_dirs()` returns unique existing recipe directories, resolved in this order:

1. Paths in `MUDOS_RECIPES` (colon-separated, in the order specified).
2. The repository `recipes/` directory relative to the daemon's source.
3. `$XDG_DATA_HOME/mudos/recipes`, falling back to `~/.local/share/mudos/recipes`.
4. `/usr/share/mudos/recipes`.

Loaders use `setdefault` by recipe ID or slug, so the earliest matching entry wins. A user's local recipe overrides the installed system copy, while a source checkout or `MUDOS_RECIPES` can take precedence over user data. For local changes to a recipe, retain the same ID/slug, copy the complete recipe into the appropriate directory, then restart the development service. Invalid recipes are logged and skipped.

## Adding supported data

Use upstream project identities, supported release assets and actual emulator settings. Prefer existing recipes as examples and verify installed and clean-start behaviour, including missing requirements and removal. Provider code uses the system recipe to identify ROMs and BIOS destinations. Port setups operate on the player's existing game files, and community-client recipes define managed overlays or separate installs so original-game launches remain possible where compatible.

See [daemon provider documentation](../daemon/README.md) and [credits](../docs-site/credits.md) for upstream projects.
