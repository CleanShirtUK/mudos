# Cloud saves and local backups

Some stores keep your saves online. RomM can also copy saves for emulated games. Use **Saves** to back up games that lack this option.

## Check a game's cloud saves

1. Open a supported game's details in Library.
2. Select **Cloud saves** to see its status and sync options. If local and online saves conflict, read the timestamps and choose which version to keep.
3. Quit games normally and allow the save operation to finish before powering down the console. Uninstalling a game from the library keeps its saves on the console.

## Set up Saves

Open **System › Accounts and saves › Saves**. Check **Status**. Once set up, **Copied to** and **Folder** show where the copies go.

=== "Google Drive"

    1. Select **Use Google Drive** when offered.
    2. Scan the code under **Scan with your phone** and allow access to Google Drive. If asked, enter **Code from Google Drive** and choose **Connect**. During RC1 (while Google OAuth verification is pending), Google may show *"Google hasn't verified this app"* — choose **Advanced → Continue** to approve `drive.file` access for your `mudos-saves` folder. See the [Privacy policy](../privacy.md).
    3. Return to **Saves**. Check that **Status** shows **On** and **Copied to** shows **Google Drive**.

=== "Computer at home (SSH)"

    1. Prepare a computer or server with SSH access and a folder in your user account for your backups.
    2. Select **Use a computer at home**. If a computer is already listed, choose **Change the home computer**.
    3. Fill in **Computer's name or address**, **User name there**, **Password there** and **Folder for the saves**. Select **Connect**.
    4. If you copied computer settings from your USB stick, choose **Finish setting up**. Enter the password once. Mudos uses a key next time.

Mudos can copy saves after you quit a game. One copy stays on the console. When you switch destinations, Mudos tries to copy your old saves. If it cannot reach the old destination, **Switch anyway** uses the copies on this console.

!!! tip "Have a backup before resetting"
    Confirm your latest backup is accessible, especially before a factory restore or replacing your drive. The browser's Files page can help you copy saves kept on the console.

!!! info "Powered by"
    [Ludusavi](https://github.com/mtkennerly/ludusavi) identifies and backs up game saves, [rclone](https://rclone.org/) moves Saves to your chosen destination, and store services such as [GOG Comet](https://github.com/imLinguin/comet) and [RomM](https://github.com/rommapp/romm) handle their own supported saves.
