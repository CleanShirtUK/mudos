# Console service (`mudosd`)

`mudosd` is the shared Python 3 service for the console and GTK desktop launcher. It owns persistent game/account state, background work and integration with external game tools. The UI clients consume newline-delimited JSON-RPC 2.0 requests, responses and push notifications over a Unix socket.

## Runtime and module map

- `mudosd/__main__.py` constructs `Context`, providers and service managers, registers RPC endpoints, starts `RpcServer` and runs one asyncio event loop. It accepts `--mode console|desktop`, `--profile pc|bc250|handheld|desktop` and `--socket`. Default sockets are `$XDG_RUNTIME_DIR/mudos.sock` and `$XDG_RUNTIME_DIR/mudos-desktop.sock` respectively.
- `rpc.py` dispatches registered handlers, supports async and synchronous results, reports JSON-RPC errors and broadcasts notifications. `db.py` uses SQLite to persist provider entries, user settings, metadata and achievements. `paths.py` resolves storage paths. `jobs.py` owns download and update progress, cancellation and scheduling.
- `library.py` builds the public library records, merges provider metadata and artwork, refreshes provider catalogues and exposes library RPC operations. `store.py` handles discovery and store detail data separately from owned/available entries.
- `launcher.py` manages launch preparation, game lifetime, freeze/thaw, graceful quit and cleanup. `system/lib/mudos-game-wrapper` applies the per-launch configuration to commands started through a store client, including community-client executable/argument rewrites. Console-owned launches run in transient scopes to manage their entire process tree. Desktop Steam can hand off to the existing native client.
- `community_clients.py` reads community-client recipes, resolves release assets, installs overlay or separate layouts, tracks managed files and applies launch rewrites. Overlay removal restores replaced base-game files and preserves untracked mods. `anticheat.py` consults AreWeAntiCheatYet and explicit EA Javelin rules, with supported community replacements exposed through the library.
- `updates.py` checks release and package availability and handles independent Mudos/system updates, status notifications, channel choices and snapshot actions. Root-owned `system/lib/mudos-update` runs the privileged update scopes, takes snapshots and checks the graphics runtime.
- `companion.py` serves the local HTTP browser interface (`web/companion.html`), manages short-lived pairing codes and paired devices, routes uploads into Inbox and exposes user-authorized file and metadata-key operations.
- `saves.py`, `homesaves.py` and `cloud_login.py` coordinate store/RomM saves and unattended Ludusavi/rclone backups. `mods.py`, `gamebanana.py`, `thunderstore.py`, `emulator_mods.py` and the Steam provider manage catalogue and local mods.
- `hardware/` contains hardware-profile implementations for BC-250 and handhelds. `system.py`, `storage.py` and `network.py` expose console settings and hardware actions through the appropriate system interfaces.

## Provider contract

`providers/base.py` supplies `Provider`, `LaunchSpec`, `SignIn` and `ProviderError`. Providers identify themselves with `id`, `name` and `kind`. Implement the methods relevant to each source, including availability/account inspection, sign-in stages, `catalogue()`, `install(game, job, install_root)`, `uninstall(game)`, `updates()`, `update(game, job)` and `launch(game)` returning a `LaunchSpec`. Long operations use the shared jobs and async helpers. Provider-specific authentication, catalogue parsing and command construction stay in the provider.

`LaunchSpec` includes argv, environment, cwd and pointer mode, with optional retry, cleanup, launcher handoff and window/error-handling hooks. `SignIn` describes webview, QR or form collection rather than making a provider draw its own UI. The service reports errors to the client through the RPC abstraction.

### Stable identity and deduplication

The provider's game ID (`provider:key`) is durable. `Database.sync_provider` reconciles each source's catalogue. `Library.update_via()` maps base game IDs to installed native versions with `PLAYS` and `VIA`; `playWith` stores the selected launch route. Base titles can therefore appear once while supporting multiple ways to play. `Library.update_partners()` derives Xbox and publisher link state from both catalogues, preserving publisher installation IDs, saves, history and controls. Public game records expose link and compatibility flags so the clients display the right actions. Keep those relationships intact when adding alternate install or launch flows.

## Development and tests

From the repository root:

```sh
./tools/dev.sh test-one test_mods
./tools/dev.sh test
./tools/dev.sh check-py
```

With only the tracked source available, the full-suite equivalent is:

```sh
cd daemon
python3 -m unittest discover -s tests -q
```

Tests under `tests/` use unittest and cover provider parsing, credentials, launcher behaviour, snapshots, storage, hardware, saves, compatibility and job state. Run the full suite before committing. See [architecture notes](../docs/architecture.md) for original design context and [recipes](../recipes/README.md) for data-driven provider configuration.
