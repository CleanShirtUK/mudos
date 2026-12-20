# Cloud saves & Home Saves

Your store's own cloud service keeps supported games in sync. Emulated games connected to RomM can sync saves through RomM. Mudos Home Saves backs up saves for games without a suitable store cloud.

## Check a game's cloud saves

1. Open a supported game's details in Library.
2. Select **Cloud saves** to see its status and sync options. If local and online saves conflict, read the timestamps and choose which version to keep.
3. Quit games normally and allow the save operation to finish before powering down the console. Uninstalling a game from the library keeps its saves on the console.

## Set up Home Saves

Open **System › Saves**. This opens **Home Saves** and shows the current destination and last backup.

=== "Google Drive"

    1. Select **Connect Google Drive** when offered.
    2. Scan the approval QR code with your phone, sign in to Google and approve access as requested.
    3. Return to the console and check that the destination and status are shown in Home Saves.

=== "SSH server"

    1. Prepare a computer or server with SSH access and a folder in your user account for your backups.
    2. Select **Set up SSH server**.
    3. Enter the server name or address, your user name and password there, and the folder. Select **Connect**.
    4. Follow the on-screen confirmation. Mudos adds its key for future connections. If you imported server settings from a setup seed, use **Finish setting up** to enter the password once.

After you play and quit a game, Mudos can back up its saves to the chosen destination. A local backup also stays on the console. Home Saves shows additional destinations when configured and available. To switch destination, follow the migration prompts and confirm only once you understand where your existing saves are.

!!! tip "Have a backup before resetting"
    Confirm your latest backup is accessible, especially before a factory restore or replacing your drive. The browser's Files page can help you copy saves kept on the console.

!!! info "Powered by"
    [Ludusavi](https://github.com/mtkennerly/ludusavi) identifies and backs up game saves, [rclone](https://rclone.org/) moves Home Saves to your chosen destination, and store services such as [GOG Comet](https://github.com/imLinguin/comet) and [RomM](https://github.com/rommapp/romm) handle their own supported saves.
