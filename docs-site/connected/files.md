# Sending files from a phone or computer

You can add ROMs, BIOS files and mods, manage your own files, collect screenshots and enter optional account keys from a browser on your local network.

## Pair a device

1. Connect the console and your phone or computer to the same network.
2. On Mudos, open **System › Files and downloads › Files from phone or computer**.
3. On a **phone**, open the camera and scan the QR code on the TV. Open the offered link.
4. On a **laptop or desktop**, type the address shown on the TV into the browser and enter the six-character **Pairing code**.
5. Complete pairing. You should see **Send files**, **Files**, **Add game**, **Keys**, **Remote access** and **Terminal** in the browser. If the code expires, use the fresh code on the console.

<figure markdown>
  ![Files from phone or computer showing a QR code, six-character pairing code and address](../assets/screenshots/files.webp)
  <figcaption>Example pairing screen. Use the address and code displayed on your own console.</figcaption>
</figure>

To unpair a device, open **Files from phone or computer**. Select it under **Paired devices** and press **A** for **Remove**. If it also has remote access, choose **Remove, and end remote access** or **Remove, keep remote access**.

## Upload and manage files

1. In the browser, choose **Send files**. Select **both the file type** (for example ROM, BIOS / firmware, save or mod) **and the target system** before uploading, then tap the drop area to choose files or drag files onto it. Uploads wait until both are chosen so files never land in the wrong folder.
2. Wait for the upload to complete. Mudos moves the file straight to its destination and refreshes your library when needed.
3. Choose **Files** to browse `/home/mudos`, mounted game/USB drives, and quick-jump bookmarks (ROMs, BIOS, saves, screenshots, logs, themes, Inbox). You can upload files or folders directly (including drag-and-drop), toggle hidden dotfiles, copy/move/delete multiple items, stream **ZIP64 downloads of any size** (no 4 GB limit), extract `.zip`/`.tar.*` archives, preview images, and edit text/config files up to 2 MB.
4. Use **Library** and **System › Console › Storage** to manage games from stores.

## Add PC games

Choose **Add game** in Companion to bring over standalone PC games you already own:

- Upload a **folder**, archive (`.zip`, `.tar.*`, `.7z`), **Windows `.iso` disc image**, `.exe`/`.msi` installer, or Linux AppImage / binary.
- Disc images (`.iso`) and Windows installers launch inside their own Proton prefix with `D:` mapped automatically during setup. Afterward, Mudos detects the installed game executable and matches IGDB metadata, artwork, GameBanana mods and Fusion Fix.
- If a game already sits on a connected USB drive or in `Inbox`, you can also import it straight from the console without re-uploading it over the network.

## Remote access and the terminal

Turn on **System › Advanced › Remote access** on the console to use SSH or the **Terminal** tab:

- The console runs games as the unprivileged, passwordless `mudos` account.
- Administrative commands (`sudo` and `su - admin`) use the separate `admin` account, which starts locked. Set a password or add an `admin` SSH key under **Remote access**, then approve the request on the console TV.
- The **Terminal** tab opens an embedded `xterm.js` shell that logs in directly as `admin` once an `admin` password is set (otherwise as `mudos`, where you can run `su - admin` for `sudo` tasks). Turning Remote access off closes all active terminal sessions immediately.

## Add artwork and metadata keys

The optional keys improve descriptions, genres and artwork for games Mudos cannot otherwise identify.

1. On your phone or computer, pair as above and choose **Keys**.
2. For SteamGridDB, open [SteamGridDB](https://www.steamgriddb.com/) and go to your profile's **Preferences › API › Generate API key**. Paste it in the **API key** field.
3. For IGDB, open [Twitch Developer Console](https://dev.twitch.tv/console). Register an application with `http://localhost` as the OAuth redirect and **Application Integration** as the category. Open **Manage**, create a secret with **New Secret**, and copy the client ID and secret into the IGDB fields.
4. Choose **Check and save**. Wait for validation. Mudos starts looking up games automatically. On the console, **System › Advanced › Artwork and game details** shows whether the keys are set.

!!! tip "Slow or failed uploads"
    Keep the device on the same network, check the console has storage space and leave the browser open until the transfer finishes. Double-check the selected file type and target system before uploading BIOS, keys or firmware.

!!! info "Powered by"
    [IGDB](https://api-docs.igdb.com/) and [SteamGridDB](https://www.steamgriddb.com/) provide the optional richer game information and artwork. [RomM](https://github.com/rommapp/romm) can manage a separate emulated-game collection.
