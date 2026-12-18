# Home Saves on a cloud service

Built on 2026-12-15 for the round 2 checks. Google Drive and Dropbox are the v1 cloud choices and ship with Mudos's built-in OAuth app registrations, so **Connect Google Drive** and **Connect Dropbox** appear out of the box in **System › Home Saves** alongside SSH.

An optional local `~/.config/mudos/home-saves/clients.json` (mode 0600, directory 0700) can override either built-in client ID/secret or disable an entry with `null` for development or custom deployments. Never commit private override files.

| Key | Fields in its object | Sign-in to check |
|---|---|---|
| `drive` | `clientId`, `clientSecret` for a TV device client | Scan Google's code. Check the app can create and reopen its own files with drive.file. |
| Deferred: `onedrive` | `clientId` for a public device client | Scan and enter the code. Check offline_access, Files.ReadWrite and the default drive. |
| `dropbox` | `clientId` for an app with offline access | Scan, approve and enter the returned code on the console. Uses PKCE. |
| Deferred: `nextcloud` | Empty object | Enter the HTTPS server address and scan to grant an app password through Login Flow v2. |
| Deferred: `webdav` | Empty object | Enter the HTTPS WebDAV folder, user name and an app password on the console. Plain WebDAV has no common phone approval step. |

Use a disposable test account for each provider. The
connection check creates the mudos-saves folder. The console switches only
after that succeeds. The previous local backups and connection files stay
on disk. Turning off stops syncing and keeps credentials. A new cloud
connection has its own local copy. Only the active destination receives
backups. The USB seed path remains SSH only.

The daemon tests use simulated approvals. Check a real sign-in, a token
refresh, an upload and a restore on another console before enabling any
service by default. Check B, refused consent and expiry leave the current
destination alone.
