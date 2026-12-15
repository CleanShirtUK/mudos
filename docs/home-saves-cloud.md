# Home Saves on a cloud service

Built on 2026-12-15 for the round 2 checks. The choice of services to ship
is open. With no configuration the console offers the existing SSH setup.

The service reads `~/.config/mudos/home-saves/clients.json` on opening
Home Saves. Each key enables an entry. Use only the entries being tested.
Keep this file private (mode 0600, directory 0700). App registrations and
the provider's consent to the scopes below are needed before testing OAuth.
Never put the file on the installation image or in the repository.

| Key | Fields in its object | Sign-in to check |
|---|---|---|
| `drive` | `clientId`, `clientSecret` for a TV device client | Scan Google's code. Check the app can create and reopen its own files with drive.file. |
| `onedrive` | `clientId` for a public device client | Scan and enter the code. Check offline_access, Files.ReadWrite and the default drive. |
| `dropbox` | `clientId` for an app with offline access | Scan, approve and enter the returned code on the console. Uses PKCE. |
| `nextcloud` | Empty object | Enter the HTTPS server address and scan to grant an app password through Login Flow v2. |
| `webdav` | Empty object | Enter the HTTPS WebDAV folder, user name and an app password on the console. Plain WebDAV has no common phone approval step. |

For example, a test machine with only the two WebDAV choices uses
`{"nextcloud": {}, "webdav": {}}`. Use a disposable test account. The
connection check creates the mudos-saves folder. The console switches only
after that succeeds. The previous local backups and connection files stay
on disk. Turning off stops syncing and keeps credentials. A new cloud
connection has its own local copy. Only the active destination receives
backups. The USB seed path remains SSH only.

The daemon tests use simulated approvals. Check a real sign-in, a token
refresh, an upload and a restore on another console before enabling any
service by default. Check B, refused consent and expiry leave the current
destination alone.
