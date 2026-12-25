# Installing Mudos

Follow the steps below to install Mudos OS on a dedicated console. For the companion app on your existing Linux PC, see [Installing Mudos Desktop](#installing-mudos-desktop-instead-of-mudos-os).

## Make a bootable USB

Choose the build for the console you will install Mudos OS on.

| Mudos OS build | Release image |
| --- | --- |
| Standard PC Build | `mudos-pc-*.iso` |
| Handheld Build (Steam Deck) | `mudos-handheld-*.iso` |
| ASRock BC-250 Build | `mudos-bc250-*.iso` |

!!! tip "Recommended — use Mudos Desktop on Linux"
    The USB Stick Creator prepares the `MUDOS-SEED` partition with Wi-Fi, time zone, theme, API keys and Home Saves, and can carry pre-signed store and social accounts in `mudos-accounts.enc`, encrypted with a six-digit PIN. Prepare Epic Games, GOG, EA, Battle.net, Ubisoft Connect, Xbox / Game Pass, Discord and Fluxer at your desktop. On the new console, enter the PIN once and scan Steam Guard's two QR codes. This avoids typing each store's credentials with the controller.

    Ordinary ISO flashers such as balenaEtcher, Rufus and `dd` are supported alternatives. With these, you set up Wi-Fi and accounts on the console.

Use the instructions for the computer you are preparing the USB stick on. The recommended Linux method is below, followed by manual flashing options.

!!! warning "The USB stick will be erased"
    Back up anything you want to keep and verify the selected USB stick's name and size before flashing it.

=== "Linux (recommended)"

    [Install Mudos Desktop](#installing-mudos-desktop-instead-of-mudos-os), then start its USB Stick Creator with `~/.local/bin/mudos-desktop --usb-creator`.

    1. Plug in a spare USB stick and open **USB Stick Creator**.
    2. Under **1. Choose Mudos OS Build**, pick the build for your target console from the table above.
    3. Choose **Release Channel**. **Main (Stable)** uses full releases and **Dev (Pre-release)** uses development releases. By default, the creator downloads the latest matching ISO automatically. Use **Choose Local .iso…** if you already have the correct image from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    4. Under **2. Pre-Seed Keys & Setup Info (Optional)**, enter your metadata keys, RomM details, RetroAchievements, Home Saves server details and Wi-Fi. The creator also carries the time zone and console defaults, including theme. **Import Keys** is available when the creator is connected to your Mudos Desktop configuration.
    5. Under **3. Accounts to Pre-Seed (Optional)**, turn on **Pre-seed my accounts**. Select **Sign In** for each store or social service you use. These sessions are prepared in a separate staging area for the console. Xbox / Game Pass uses the shared system keyring. Wait for each account to show that it is signed in.
    6. Keep the six-digit **Console PIN**. You can generate a new one with the refresh button. Leave **One-time stick** enabled (the default) to remove the encrypted account file from the USB after it is copied during installation. Optionally enable **Also sign in to launcher runtimes** and sign in to the **Ubisoft Connect runtime** and **Battle.net runtime**. This installs their Windows clients on the desktop first (about 1 GB each), so allow extra time and space. Otherwise, finish these runtime sign-ins when needed on the console.
    7. Under **4. Select USB Stick & Write**, choose the USB stick in **Target USB Drive**. Compare its name and size to your actual stick. If needed, select **Refresh Drives**.
    8. Click **Create Bootable USB**, then **Erase & Flash USB**. Wait for **USB Stick Ready**. If you pre-seeded accounts, keep the PIN displayed after writing until the console asks for it. The creator removes the staging home after successfully writing the account bundle.

    !!! note "Keep your seed and PIN private"
        The account file encrypts your store and social tokens and service keys with the PIN. Wi-Fi details (including the password), time zone and appearance stay readable so setup can run unattended. With account pre-seeding disabled, the portable keys are also stored in readable JSON. See [USB seed security](../recovery/faq.md#how-does-the-usb-seed-protect-my-accounts).

=== "Windows (manual)"

    1. Download the correct `.iso` for your console from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    2. Download and install [balenaEtcher for Windows](https://etcher.balena.io/). Plug in a spare USB stick and open Etcher.
    3. Choose the downloaded ISO using the image selection button.
    4. Choose the USB stick as the target. Check its name and capacity, then select **Flash!** and approve the administrator prompt if asked.
    5. Wait for flashing and validation to finish, then safely eject the USB stick.

    Rufus is also a supported manual ISO flashing option on Windows. Use DD image mode if it prompts for the write mode.

=== "macOS (manual)"

    1. Download the correct `.iso` for your console from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    2. Download [balenaEtcher for macOS](https://etcher.balena.io/) for your Mac (Apple Silicon or Intel), install it and open it. Plug in a spare USB stick.
    3. Choose the downloaded ISO using the image selection button.
    4. Choose the USB stick as the target. Check its name and capacity, then select **Flash!** and authorize the operation if prompted.
    5. Wait for flashing and validation to finish, then safely eject the USB stick.

=== "Linux (manual)"

    Download the correct `.iso` from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), open [balenaEtcher for Linux](https://etcher.balena.io/), select the ISO and your USB stick, then flash and validate the image using the same steps as Windows or macOS. A raw whole-device ISO write with `dd` is also supported. Check the device path and unmount the stick's partitions before writing.

All manual methods skip the Desktop pre-seeding steps. Connect to Wi-Fi and sign in to your accounts on the console after installation.

## Boot and install

=== "Generic PC"

    Use the USB stick prepared with **Standard PC Build**. Restart the target PC with the USB inserted and select it in your firmware's boot-device menu.

    On **Installation Mode**, choose **Install alongside existing OS** when enabled and review the partition plan before selecting **Install Mudos Alongside**. If you want to dedicate the entire drive to Mudos, choose **Erase disk and install Mudos**.

    !!! info "When alongside installation is unavailable"
        The installer explains why **Install alongside existing OS** is disabled when a drive layout cannot be resized safely. Back up your drive before choosing either mode, or use Mudos Desktop if you want a launcher on your existing Linux OS.

=== "Steam Deck"

    Use the USB stick prepared with **Handheld Build (Steam Deck)**. Power off the Deck, connect the USB stick through USB-C or a dock, and choose the installer from the Deck's boot-device menu. Use the common steps below to install onto the intended drive. Keep the Deck connected to power while it installs.

=== "ASRock BC-250"

    Use the USB stick prepared with **ASRock BC-250 Build**. Connect your display, cooling fan, USB controller and network. Boot from the USB stick using the board's firmware boot-device menu. Install using the common steps below. Leave the board at stock settings for the initial installation. Guided tuning is available once setup starts.

### Common installer steps

1. Choose **Begin Installation**.
2. Connect to the network if prompted. For Wi-Fi, choose a network and enter its password. Select **Continue to Drive Selection**.
3. On **Choose Installation Drive**, highlight your target internal disk and check its model and size.
4. On **Installation Mode**, choose **Install alongside existing OS** (when enabled) or **Erase disk and install Mudos**.
5. For alongside installs, review the partition plan and confirm with **Install Mudos Alongside**. For full-disk installs, read the erase confirmation carefully before continuing — everything on the selected drive will be deleted.
6. Wait for **Mudos OS Is Installed!**. Choose **Restart Now**, remove the installer USB and let the internal drive boot.

!!! warning "Back up before installing"
    **Erase disk and install Mudos** deletes everything on the selected target drive. Even when using **Install alongside existing OS**, back up important data before modifying partitions. On a fresh whole-drive install, the installer also creates an offline recovery partition.

!!! info "Screenshot pending physical UAT"
    Installer drive selection and erase confirmation, captured on a spare drive.

## Finish first-boot setup

1. At **Welcome**, choose **Get started**. Use **Connect to Wi-Fi** if the console is offline.
2. If **Unlock your accounts** appears, check **From your USB stick**. Enter your six-digit PIN with the D-pad and **A**. Use **X** for **Delete**. The last digit submits the PIN. Press **Menu** for **Skip** to continue without unlocking. If you lost your PIN, press **Y** for **I don't have it**. Confirm **Delete them** to delete the accounts from this console and sign in separately.
3. On **Steam**, choose **Scan the codes**. Use the Steam app on your phone.

    - **Code 1 of 2** signs in to Steam for your library and downloads.
    - **Code 2 of 2** lets games check with Steam before they start. It appears after you approve the first code. Steam finishes setting up in the background.

    Press **X** for **Skip for now** on the second code. You can still play games that need only the first code. To skip both, choose **Skip for now** at **Steam**. If you already approved the first code, choose **Scan the second code**. See [Steam sign-in](../games/stores.md#steam-sign-in).

4. Check **Time zone** if asked. Choose the suggested city or **Choose another city**. Without a suggestion, select **Choose your time zone**. At **Dates and numbers**, check the examples and select **Continue**.
5. At **Your accounts**, sign in to the other stores you use. Press **Y** for **Type on your phone** or **Menu** for **Continue**. Finish signing in to Battle.net and Ubisoft Connect on first play or in **System › Accounts and saves › Accounts**.
6. On BC-250 hardware, choose **Tune my BC-250** or **Skip for now** at **BC-250 tuning**.
7. At **Ready to play**, choose **Start playing**. On **Setting up your library**, press **A** for **Start playing** when offered, or wait for **All set**. Home opens automatically.

You should see the console's Home screen. Go to **Ready to install**, choose a game and install it. Find it in **Library** afterwards. [Learn to navigate the console](../everyday/navigation.md).

## Installing Mudos Desktop instead of Mudos OS

Mudos Desktop is a game launcher and USB Stick Creator that installs as an app on your existing Linux desktop. You can use it alongside your usual apps and keep your current OS.

1. Download and extract the Mudos Desktop bundle from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), or obtain the Mudos source from the [project repository](https://github.com/CleanShirtUK/mudos).
2. Open a terminal in the extracted folder or project checkout and install the desktop companion for your current user with `./desktop/install-desktop.sh --user`.
3. Start `~/.local/bin/mudos-desktop` and follow the desktop app's setup pages to connect accounts and enter optional keys.

For a Mudos OS console, we recommend using the [Linux USB creation steps](#make-a-bootable-usb) to prepare the installer and accounts together.

!!! info "Powered by"
    The console uses [CachyOS](https://cachyos.org/) and the installer provides recovery with [Limine](https://github.com/limine-bootloader/limine) and [Snapper](https://github.com/openSUSE/snapper). Mudos Desktop uses [GTK](https://www.gtk.org/) and [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita).
