# itch.io for Mudos

L3 is a post-v1 experiment. The daemon reads the Boolean library setting
`itchio.enabled` at startup. Missing or false keeps the source out of the
provider list. Setting it back to false and restarting hides its cached cards
and leaves the installs and account data on disk. There is no new settings UI.

## What is wired up

- The source is `itchio`. Game IDs use the numeric itch.io game ID, for
  example `itchio:9`. The library merges all pages of
  `Fetch.ProfileOwnedKeys` and completed installs from `Fetch.Caves`.
  Butler calls each install a cave. A cave wins over the library entry for
  the same game. A pending install does not count. Mudos currently shows one
  install per game, with its cave ID, path and size.
- HTML games without a Linux or Windows download stay visible with a browser
  explanation. Games tagged for both browser and desktop can install. The
  existing game page and install checks use the same reason.
- Downloads selects the drive. Butler gets a separate itch.io install location
  there. Mudos prefers Linux, then Windows, and skips demos, preorders and
  extras. It checks for an existing download key before queueing, including
  updates. A bundle entitlement alone is refused. Mudos has no claim or
  purchase flow. Search, collections and unowned free games are out of scope.
- Downloads drives `Install.Queue` and `Install.Perform`, displays progress
  and speed, and sends `Install.Cancel` on interruption. Resuming a paused job
  in the same daemon reuses its staging folder. After a daemon restart the
  queue may start over. Butler handles file removal through
  `Uninstall.Perform`. System updates pick direct updates only. Switching
  channels, cleaning abandoned staging folders and moving an existing cave
  between drives need more work.
- With `Launch.Inspect` and `Launch.External`, Mudos picks a single playable
  target, uses Butler's validated arguments and working directory and starts
  it in the normal game scope. Windows targets use umu and the game's own
  prefix. Butler receives start and exit acknowledgements for its install
  lock and playtime tracking. Scoped credentials go to the child environment
  and stay out of the wrapper file. Only an unknown method (-32601) selects
  the older `Launch` path. Butler then owns the process. The detached handoff
  lacks Mudos scope control, forced quit, overlays and normal exit tracking.
  Multiple ambiguous targets, licence prompts, web, shell and URL actions
  need more UI. Mudos cannot accept a licence for the player.
- Sign-in uses the existing web view, a ten-minute, single-use OAuth state and
  S256 PKCE. Butler exchanges the code and stores the credentials. Mudos saves
  the numeric profile ID in `itchio.profile`. Saved sign-in goes through
  `Profile.List` and `Profile.UseSavedLogin`. Sign-out uses `Profile.Forget`.

A signed-out source follows the usual account rules. Installed games appear
again when the player signs back in. Butler can resume a partial download
only if the installed version accepts the saved operation ID and staging
folder. Verify this before relying on pause for large downloads.

## Supplying Butler

A future installer needs to read
`https://broth.itch.zone/butler/<goos>-<goarch>/LATEST` and download the
matching `https://broth.itch.zone/butler/<goos>-<goarch>/<version>/archive/default`.
Use the host architecture, for example `linux-amd64`. Before shipping, check
the latest release for the two external launch methods and record a tested
version for each architecture. The supplied reference has them. The release
status in L3 was not checked online during this offline implementation.

Verify the archive against a signed release manifest or a trusted digest
pinned in the Mudos release. Establish that trusted source before enabling
downloads. Extract into a private staging directory, reject paths and links
that escape it, check the executable version and architecture and test the
authenticated handshake in an isolated database. Install the complete
verified tool tree under `Paths.data / "tools/butler"` with the executable
named `butler`. The provider expects this path. It never fetches the tool.

Check for updates periodically since old clients can lose API access.
Wait for launches and Downloads to finish, stop the daemon, and back up
the private provider directory at `Paths.provider_config("itchio")`. It
includes `butler.db`, which maps installations to folders and holds saved
logins. Keep this backup private. Swap the verified release atomically, test
startup, and keep the previous version and a matching pre-migration database
for rollback. Never share a live database with the itch app or another
daemon. Keep all RPC logging off. Avoid logging callback URLs, raw errors,
cookies, secrets, download keys and game environments.

## Evidence and first account checks

The tests in `daemon/tests/test_itchio.py` use a fake subprocess and a fake
JSON-RPC server over paired asyncio streams. They exercise the wire protocol,
pagination, entitlement checks, Downloads pause and resume, updates, removal,
both launch paths, OAuth, browser restrictions and the registration gate.
The launcher test mocks process creation. The checks used a temporary home
inside the checkout. All replies were synthetic. The real binary, account
flow, game files and storage hardware still need verification.

Run the focused test in a shell with HOME and TMPDIR pointing to fresh
temporary directories inside the checkout.

```sh
cd daemon && python3 -B -m unittest discover -s tests -p test_itchio.py
```

1. Josh should register the app with itch.io under OAuth applications.
   Register the exact `REDIRECT` in `daemon/mudosd/providers/itchio.py`
   (`mudos://itchio/oauth`) and put the public ID in `CLIENT_ID` there.
   The empty default reports that sign-in is not set up yet.
2. Use a disposable Mudos profile and an isolated games directory. Supply a
   verified Butler as described above. In that profile's Mudos database call
   `db.set_setting("itchio.enabled", True)` during setup and restart the daemon.
   Confirm that the new source appears once. Check the callback capture in
   desktop and console sign-in, then restart and verify saved login.
3. Compare the library with games already owned. Include an already redeemed
   bundle game, a browser-only title and a page offering HTML plus a Linux
   download. Check that a bundle-only entitlement cannot reach the queue.
   Confirm game IDs and installed badges after another refresh.
4. Use a small, already owned, disposable Linux game. Watch progress,
   pause, resume, check the bytes retained and try a separate cancellation.
   Check a direct update. Test uninstall last and confirm Butler removed
   only that install. Repeat on a second drive.
5. Check launch, deliberate quit, early exit, playtime and locks with a
   native game and a Windows game. Exercise each supported Butler version.
   Verify the shell display and gamepad on the older handoff path. Check
   logs and wrapper state for credential leaks. Finally test sign-out, an
   offline restart and disabling the source.
