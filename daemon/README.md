# Console service (`mudosd`)

`mudosd` is the shared Python 3 service for the console and GTK desktop launcher. It owns persistent game/account state, background work and integration with external game tools. The UI clients consume newline-delimited JSON-RPC 2.0 requests, responses and push notifications over a Unix socket.

## Runtime and module map

- `mudosd/__main__.py` constructs `Context`, providers and service managers, registers RPC endpoints, starts `RpcServer` and runs one asyncio event loop. It accepts `--mode console|desktop`, `--profile pc|bc250|handheld|desktop` and `--socket`. Default sockets are `$XDG_RUNTIME_DIR/mudos.sock` and `$XDG_RUNTIME_DIR/mudos-desktop.sock` respectively.
- `rpc.py` dispatches registered handlers, supports async and synchronous results, reports JSON-RPC errors and broadcasts notifications. `db.py` uses SQLite to persist provider entries, user settings, metadata and achievements. `paths.py` resolves storage paths. `jobs.py` owns download and update progress, cancellation and scheduling.
- `library.py` builds the public library records, merges provider metadata and artwork, refreshes provider catalogues and exposes library RPC operations. `store.py` handles discovery and store detail data separately from owned/available entries.
- `launcher.py` manages launch preparation, game lifetime, freeze/thaw, graceful quit and cleanup. `system/lib/mudos-game-wrapper` applies the per-launch configuration to commands started through a store client, including community-client executable/argument rewrites. Console-owned launches run in transient scopes to manage their entire process tree. Cleanup thaws scopes before stopping them, tracks child Flatpak scopes throughout each game and ends leftover game units before the next console launch. Desktop Steam can hand off to the existing native client.
- `community_clients.py` reads community-client recipes, resolves release assets, installs overlay or separate layouts, tracks managed files and applies launch rewrites. Overlay removal restores replaced base-game files and preserves untracked mods. `anticheat.py` consults AreWeAntiCheatYet and explicit EA Javelin rules, with supported community replacements exposed through the library.
- `updates.py` checks release and package availability and handles independent Mudos/system updates, status notifications, channel choices and snapshot actions. Root-owned `system/lib/mudos-update` runs the privileged update scopes, takes snapshots and checks the graphics runtime.
- `companion.py` serves the local HTTP browser interface (`web/companion.html`), manages short-lived pairing codes and paired devices, routes uploads into Inbox and exposes user-authorized file and metadata-key operations.
- `saves.py`, `homesaves.py` and `cloud_login.py` coordinate store/RomM saves and unattended Ludusavi/rclone backups. `mods.py`, `gamebanana.py`, `thunderstore.py`, `emulator_mods.py` and the Steam provider manage catalogue and local mods.
- `hardware/` contains hardware-profile implementations for BC-250 and handhelds. `system.py`, `storage.py` and `network.py` expose console settings and hardware actions through the appropriate system interfaces.

## Provider contract

`providers/base.py` supplies `Provider`, `LaunchSpec`, `SignIn` and `ProviderError`. Providers identify themselves with `id`, `name` and `kind`. Implement the methods relevant to each source, including availability/account inspection, sign-in stages, `catalogue()`, `install(game, job, install_root)`, `uninstall(game)`, `updates()`, `update(game, job)` and `launch(game)` returning a `LaunchSpec`. Long operations use the shared jobs and async helpers. Provider-specific authentication, catalogue parsing and command construction stay in the provider.

`LaunchSpec` includes argv, environment, cwd and pointer mode, with optional retry, cleanup, launcher handoff and window/error-handling hooks. `SignIn` describes webview, QR or form collection rather than making a provider draw its own UI. The service reports errors to the client through the RPC abstraction.

## Account seeding and sign-in

### USB account bundle

`mudosd/seed.py` (`SeedService`) imports portable settings from `mudos-seed.json` and delegates account file handling to `mudosd/seed_accounts.py`. Mudos Desktop stages new sign-ins and writes `mudos-accounts.enc` with a randomly generated six-digit PIN, salted scrypt and AES-256-GCM. The JSON envelope contains a readable, authenticated header (KDF parameters, nonce, account IDs and creation time) and base64 ciphertext. The live installer and first-boot applier hand the file to the console user at `~/.config/mudos/seed/accounts.enc`.

- `seed.status` exposes `pendingAccounts`, service IDs/names, `failures`, `retryIn` and `runtimesPending` to onboarding. `seed.unlockAccounts` decrypts off the event loop, records wrong attempts in `seed/unlock.json`, and enforces delays starting at 30 seconds after three failures, doubling to a maximum of one hour. The short PIN protects tokens on the FAT32 stick against casual access, with limited resistance to offline guessing.
- The unlock applies allow-listed account files with atomic mode-0600 writes, imports secret settings, refreshes relevant providers and returns `applied`, `failed` and `runtimesPending`. A failure for one account does not prevent applying the others. The encrypted bundle and attempt state are deleted after application. `seed.discardAccounts` removes the bundle and attempt state when the player opts to sign in manually.
- Xodus (Xbox / Game Pass) requires all four Secret Service (`libsecret` via `gi.repository.Secret`) entries for `Xodus Service`: `user-accounts-v2`, `nexus-subscription-v2`, `device-tokens` and `dev_license`, along with its provider auth file. Collection omits incomplete keyring sets and import reports a failure if the keyring cannot store all four.
- Discord and Fluxer sessions are restored from their allow-listed token/session files. After unlock, `SeedService` calls `reload_session()` on networks that implement it (Fluxer reads `providers/fluxer/session.json`) and schedules `social.refresh()`, so seeded Fluxer sessions activate without restarting the daemon.

### Deferred launcher runtimes

Optional Battle.net and Ubisoft Connect runtime credentials are stashed as mode-0600 JSON under `~/.config/mudos/seed/runtime/` until their respective Wine prefixes are ready. `apply_pending_runtimes()` runs at seed unlock and daemon start. Providers also call `apply_seeded_runtime()` after prefix setup/before client start, waiting for the prefix's wineserver to exit so it cannot overwrite registry changes. Battle.net restores `UnifiedAuth` in `user.reg` and `Battle.net.config` when present. Ubisoft restores `ConnectSecureStorage.dat`, optional `settings.yaml` and `user.vdat`, and the staging prefix's `MachineGuid` in `system.reg`. Successful application removes the runtime stash. Setup of those clients can therefore wait until first play or a request in Accounts.

`providers/ubisoft.py` also supports runtime re-sign-in when Connect's single-use remember-me token is stale. It renames nonempty `ConnectSecureStorage.dat` files to `ConnectSecureStorage.dat.mudos-stale` before invoking `optima-cli connect signin`, unless a seed was just applied. On exit it restores the old file if no new login was saved, or removes the old file if a new login exists. The provider waits for the CEF login form beyond the splash/updater, clicks the email field with `xdotool`, then emits `launcher.keyboard`. `library.clientNextField` calls `client_next_field()` to click the next login field when the OSK's Tab is pressed, returning false when ordinary Tab injection should be used.

### Steam library and runtime QR approvals

Console Steam uses Aurelia for library/download sign-in (Code 1 of 2) and a second independent Steam Guard approval for Valve's DRM runtime (Code 2 of 2). `mudosd/steam_qr.py` requests a `SteamClient`-platform session via `IAuthenticationService.BeginAuthSessionViaQR` using protobuf messages and polls `PollAuthSessionStatus`. `providers/steam.py` exposes the second QR through `library.clientSignInQr`, rotates expired or changing codes, and emits `signin.client` on approval. It closes a running client before writing four saved-login files atomically with mode `0600`.

| Linux Steam file | Saved data |
| --- | --- |
| `config/loginusers.vdf` | Account and SteamID, remembered and allowed to auto-login, marked most recent. |
| `local.vdf` | `MachineUserConfigStore/Software/Valve/Steam/ConnectCache` holds the refresh token in Valve's symmetric format (CRC32 of lower-case account name in hex plus `1` for the key, encrypted IV and AES-CBC token with SHA-256 of the account name as the encryption key). |
| `config/config.vdf` | `InstallConfigStore/Software/Valve/Steam/Accounts/<name>/SteamID` supplies the SteamID required by fresh clients. |
| `~/.steam/registry.vdf` | `Registry/HKCU/Software/Valve/Steam` sets `AutoLoginUser` and `RememberPassword`. |

The first three paths are relative to the Steam client root. `_bootstrap_client()` then starts the client silently in the background, allowing its initial runtime download and automatic sign-in to finish independently of onboarding. `settingUp` reports progress state. If Valve rejects the login, the daemon closes the client and posts a notice so the player can retry from **System › Accounts**. The shell also offers the client's own sign-in window as a fallback there.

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
