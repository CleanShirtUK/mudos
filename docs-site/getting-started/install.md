# Installing Mudos

Follow the steps below to install Mudos OS on a dedicated console. For the companion app on your existing Linux PC, see [Installing Mudos Desktop](#installing-mudos-desktop-instead-of-mudos-os).

## Make a bootable USB

Choose the build for the console you will install Mudos OS on.

| Mudos OS build | Release image |
| --- | --- |
| Standard PC Build | `mudos-pc-*.iso` |
| Handheld Build (Steam Deck) | `mudos-handheld-*.iso` |
| ASRock BC-250 Build | `mudos-bc250-*.iso` |

Use the instructions for the computer you are preparing the USB stick on.

!!! warning "The USB stick will be erased"
    Back up anything you want to keep and verify the selected USB stick's name and size before flashing it.

=== "Windows"

    1. Download the correct `.iso` for your console from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    2. Download and install [balenaEtcher for Windows](https://etcher.balena.io/). Plug in a spare USB stick and open Etcher.
    3. Choose the downloaded ISO using the image selection button.
    4. Choose the USB stick as the target. Check its name and capacity, then select **Flash!** and approve the administrator prompt if asked.
    5. Wait for flashing and validation to finish, then safely eject the USB stick.

=== "macOS"

    1. Download the correct `.iso` for your console from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    2. Download [balenaEtcher for macOS](https://etcher.balena.io/) for your Mac (Apple Silicon or Intel), install it and open it. Plug in a spare USB stick.
    3. Choose the downloaded ISO using the image selection button.
    4. Choose the USB stick as the target. Check its name and capacity, then select **Flash!** and authorize the operation if prompted.
    5. Wait for flashing and validation to finish, then safely eject the USB stick.

=== "Linux"

    [Install Mudos Desktop](#installing-mudos-desktop-instead-of-mudos-os), then start its USB Stick Creator with `~/.local/bin/mudos-desktop --usb-creator`.

    1. Plug in a spare USB stick and open **USB Stick Creator**.
    2. Under **Choose Mudos OS Build**, pick the build for your target console from the table above.
    3. Choose **Release Channel**. **Main (Stable)** uses full releases and **Dev (Pre-release)** uses development releases. By default, the creator downloads the latest matching ISO automatically. Use **Choose Local .iso…** if you already have the correct image from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
    4. Under **Select USB Stick & Write**, choose the USB stick. Compare the name and size to your actual stick. If needed, select **Refresh Drives**.
    5. Click **Create Bootable USB**, then **Erase & Flash USB**. Wait for **USB Stick Ready** before removing the stick.

    !!! tip "Optional setup seed"
        Before writing, use **Pre-Seed Keys & Setup Info (Optional)** to enter your metadata keys, RomM details, RetroAchievements, Home Saves server details, Wi-Fi and theme defaults. **Import Keys** can use your current Mudos Desktop configuration. These values are stored on the `MUDOS-SEED` partition and imported on the console's first boot. Keep the USB private because it may contain credentials. Store sign-ins are completed on the console.

    !!! info "Screenshot pending physical or desktop UAT"
        USB Stick Creator showing build selection, optional setup seed and target USB choice.

    You can also make the USB without installing Mudos Desktop. Download the correct `.iso` from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), open [balenaEtcher for Linux](https://etcher.balena.io/), select the ISO and your USB stick, then flash and validate the image using the same steps as Windows or macOS. Complete setup on the console as usual.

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
2. Confirm your time zone and choose language and regional formats.
3. At **Your accounts**, sign in to the stores you use. Press **Y** to use your phone for keys and supported sign-ins. Use the on-screen Continue hint when ready.
4. Set up optional frame generation if you own Lossless Scaling on Steam. Choose **Skip for now** to do it later.
5. On BC-250 hardware you can start or skip the optional guided tuning.
6. At **Ready to play**, choose **Start playing**. Your game shelves fill as stores answer and artwork downloads.

You should see the console's Home screen. Go to **Available**, choose a game and install it. Find it in **Library** afterwards. [Learn to navigate the console](../everyday/navigation.md).

## Installing Mudos Desktop instead of Mudos OS

Mudos Desktop is a game launcher and USB Stick Creator that installs as an app on your existing Linux desktop. You can use it alongside your usual apps and keep your current OS.

1. Download and extract the Mudos Desktop bundle from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), or obtain the Mudos source from the [project repository](https://github.com/CleanShirtUK/mudos).
2. Open a terminal in the extracted folder or project checkout and install the desktop companion for your current user with `./desktop/install-desktop.sh --user`.
3. Start `~/.local/bin/mudos-desktop` and follow the desktop app's setup pages to connect accounts and enter optional keys.

If you also want to prepare an installer for a Mudos OS console, use the [Linux USB creation steps](#make-a-bootable-usb).

!!! info "Powered by"
    The console uses [CachyOS](https://cachyos.org/) and the installer provides recovery with [Limine](https://github.com/limine-bootloader/limine) and [Snapper](https://github.com/openSUSE/snapper). Mudos Desktop uses [GTK](https://www.gtk.org/) and [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita).
