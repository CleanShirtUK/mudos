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

    **Erase and install** works with the common installation steps below. Choose the internal drive you intend to dedicate to Mudos.

    !!! info "Dual-boot — coming soon"
        Installation alongside CachyOS or another existing OS is in development. This section will be updated with the new installation choices and verified walkthrough once dual-boot is available. If you need to keep your current OS, use Mudos Desktop in the meantime.

=== "Steam Deck"

    Use the USB stick prepared with **Handheld Build (Steam Deck)**. Power off the Deck, connect the USB stick through USB-C or a dock, and choose the installer from the Deck's boot-device menu. Use the common steps below to install onto the intended drive. Keep the Deck connected to power while it installs.

=== "ASRock BC-250"

    Use the USB stick prepared with **ASRock BC-250 Build**. Connect your display, cooling fan, USB controller and network. Boot from the USB stick using the board's firmware boot-device menu. Install using the common steps below. Leave the board at stock settings for the initial installation. Guided tuning is available once setup starts.

### Common installer steps

1. Choose **Begin Installation**.
2. Connect to the network if prompted. For Wi-Fi, choose a network and enter its password. Select **Continue to Drive Selection**.
3. On **Choose Installation Drive**, highlight your target internal disk and check its model and size.
4. Read the erase confirmation. Proceed with **Erase Drive & Install Mudos OS** only when you are ready to wipe that drive.
5. Wait for **Mudos OS Is Installed!**. Choose **Restart Now**, remove the installer USB and let the internal drive boot.

!!! warning "Whole-drive installation"
    All data on the selected target is erased. The installer builds an offline recovery partition on a fresh drive. Keep backups of your games and settings separately.

!!! info "Screenshot pending physical UAT"
    Installer drive selection and erase confirmation, captured on a spare drive.

## Finish first-boot setup

1. At **Welcome**, choose **Get started**. Use **Connect to Wi-Fi** if the console is offline.
2. If you pre-seeded accounts, **Unlock your accounts** lists them under **From your USB stick**. Enter the six-digit PIN with the controller keypad (D-pad and **A**, **X** to delete a digit). The sixth digit submits it. Mudos imports the accounts and keys, then deletes the encrypted bundle on the console. If you lost the PIN, press **Y** (**No PIN**) and confirm **Delete them** to sign in individually, or press Start (**Later**) to defer the unlock.
3. At **Steam**, read **Two Steam Guard approvals**. Choose **Scan the two codes** and use Steam Guard in the Steam app on your phone.

    - **Code 1 of 2** signs in to Steam for your library and downloads.
    - **Code 2 of 2** signs in to Valve's background runtime, which Steam games with DRM need. The second QR code appears automatically after the first approval. Once approved, Valve's client downloads its runtime and signs in silently in the background, without opening its login window.

    Games without DRM need only the first code. Press **X** for **Skip DRM runtime for now** on the second code, or choose **Skip Steam for now** on the Steam step to do it later. If the first approval is already complete, choose **Scan code 2 of 2**. See [Steam sign-in](../games/stores.md#steam-sign-in).

4. Choose your **Time zone** if asked (a seeded time zone skips this step), then confirm **Language and region**.
5. At **Your accounts**, sign in to any remaining stores you use. Press **Y** to use your phone for keys and supported sign-ins. Press Start (**Continue**) when ready. Battle.net and Ubisoft Connect runtime sign-ins can be completed when first needed or later from **System › Accounts**, so Wine setup does not hold up onboarding.
6. At **Frame generation**, set up optional frame generation if you own Lossless Scaling on Steam. Choose **Skip for now** to do it later.
7. On BC-250 hardware, choose **Tune my BC-250** or **Skip for now** at **BC-250 tuning**.
8. At **Ready to play**, choose **Start playing**. Your game shelves fill as stores answer and artwork downloads.

You should see the console's Home screen. Go to **Available**, choose a game and install it. Find it in **Library** afterwards. [Learn to navigate the console](../everyday/navigation.md).

## Installing Mudos Desktop instead of Mudos OS

Mudos Desktop is a game launcher and USB Stick Creator that installs as an app on your existing Linux desktop. You can use it alongside your usual apps and keep your current OS.

1. Download and extract the Mudos Desktop bundle from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), or obtain the Mudos source from the [project repository](https://github.com/CleanShirtUK/mudos).
2. Open a terminal in the extracted folder or project checkout and install the desktop companion for your current user with `./desktop/install-desktop.sh --user`.
3. Start `~/.local/bin/mudos-desktop` and follow the desktop app's setup pages to connect accounts and enter optional keys.

For a Mudos OS console, we recommend using the [Linux USB creation steps](#make-a-bootable-usb) to prepare the installer and accounts together.

!!! info "Powered by"
    The console uses [CachyOS](https://cachyos.org/) and the installer provides recovery with [Limine](https://github.com/limine-bootloader/limine) and [Snapper](https://github.com/openSUSE/snapper). Mudos Desktop uses [GTK](https://www.gtk.org/) and [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita).
