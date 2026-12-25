# Sending files from a phone or computer

You can add ROMs, BIOS files and mods, manage your own files, collect screenshots and enter optional account keys from a browser on your local network.

## Pair a device

1. Connect the console and your phone or computer to the same network.
2. On Mudos, open **System › Files and downloads › Files from phone or computer**.
3. On a **phone**, open the camera and scan the QR code on the TV. Open the offered link.
4. On a **laptop or desktop**, type the address shown on the TV into the browser and enter the six-character **Pairing code**.
5. Complete pairing. You should see **Send files**, **Files**, **Keys** and **Remote access** in the browser. If the code expires, use the fresh code on the console.

<figure markdown>
  ![Files from phone or computer showing a QR code, six-character pairing code and address](../assets/screenshots/files.webp)
  <figcaption>Example pairing screen. Use the address and code displayed on your own console.</figcaption>
</figure>

To unpair a device, open **Files from phone or computer**. Select it under **Paired devices** and press **A** for **Remove**. If it also has remote access, choose **Remove, and end remote access** or **Remove, keep remote access**.

## Upload and manage files

1. In the browser, choose **Send files**. Select a file type or system when needed, then tap the drop area to choose files or drag files onto it.
2. Wait for the upload to complete. Mudos sorts supported games, ROMs and BIOS files from the Inbox. Look at the **Waiting in the Inbox** list if a file needs attention.
3. Choose **Files** to browse ROMs, BIOS, saves, screenshots or logs. Use **Upload here** and **New folder** in a writable location. You can download your files from the browser.
4. Use **Library** and **System › Console › Storage** to manage games from stores.

## Add artwork and metadata keys

The optional keys improve descriptions, genres and artwork for games Mudos cannot otherwise identify.

1. On your phone or computer, pair as above and choose **Keys**.
2. For SteamGridDB, open [SteamGridDB](https://www.steamgriddb.com/) and go to your profile's **Preferences › API › Generate API key**. Paste it in the **API key** field.
3. For IGDB, open [Twitch Developer Console](https://dev.twitch.tv/console). Register an application with `http://localhost` as the OAuth redirect and **Application Integration** as the category. Open **Manage**, create a secret with **New Secret**, and copy the client ID and secret into the IGDB fields.
4. Choose **Check and save**. Wait for validation. Mudos starts looking up games automatically. On the console, **System › Advanced › Artwork and game details** shows whether the keys are set.

!!! tip "Slow or failed uploads"
    Keep the device on the same network, check the console has storage space and leave the browser open until the transfer finishes. For a ROM or firmware mix-up, use the file-type selector instead of automatic sorting.

!!! info "Powered by"
    [IGDB](https://api-docs.igdb.com/) and [SteamGridDB](https://www.steamgriddb.com/) provide the optional richer game information and artwork. [RomM](https://github.com/rommapp/romm) can manage a separate emulated-game collection.
