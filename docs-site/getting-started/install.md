# Installing Mudos

## Make a bootable USB

Start on a Linux desktop. Download and extract the Mudos Desktop bundle from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases), or obtain the Mudos source from the [project repository](https://github.com/CleanShirtUK/mudos). Open a terminal in the extracted folder and install the desktop companion for your current user using `./desktop/install-desktop.sh --user`. Start `~/.local/bin/mudos-desktop --usb-creator`.

1. Plug in a spare USB stick and open **USB Stick Creator**.
2. Under **Choose Mudos OS Build**, pick the build for your hardware from the tabs below.
3. Choose **Release Channel**. **Main (Stable)** uses full releases and **Dev (Pre-release)** uses development releases. Use **Choose Local .iso…** if you already have the correct image from [Mudos releases](https://github.com/CleanShirtUK/mudos/releases).
4. Under **Select USB Stick & Write**, choose the USB stick. Compare the name and size to your actual stick. If needed, select **Refresh Drives**.
5. Click **Create Bootable USB**, then **Erase & Flash USB**. Wait for **USB Stick Ready** before removing the stick.

!!! tip "Optional setup seed"
    Before writing, use **Pre-Seed Keys & Setup Info (Optional)** to enter your metadata keys, RomM details, RetroAchievements, Home Saves server details, Wi-Fi and theme defaults. **Import Keys** can use your current Mudos Desktop configuration. These values are stored on the `MUDOS-SEED` partition and imported on the console's first boot. Keep the USB private because it may contain credentials. Store sign-ins are completed on the console.

!!! info "Screenshot pending physical or desktop UAT"
    USB Stick Creator showing build selection, optional setup seed and target USB choice.

## Boot and install

=== "Generic PC"

    Select **Standard PC Build** in the USB creator. Restart the target PC with the USB inserted and select it in your firmware's boot-device menu.

    **Erase and install** works with the common installation steps below. Choose the internal drive you intend to dedicate to Mudos.

    !!! info "Dual-boot — coming soon"
        Installation alongside CachyOS or another existing OS is in development. This section will be updated with the new installation choices and verified walkthrough once dual-boot is available. If you need to keep your current OS, use Mudos Desktop in the meantime.


=== "Steam Deck"

    Select **Handheld Build (Steam Deck)**. Power off the Deck, connect the USB stick through USB-C or a dock, and choose the installer from the Deck's boot-device menu. Use the common steps below to install onto the intended drive. Keep the Deck connected to power while it installs.

=== "ASRock BC-250"

    Select **ASRock BC-250 Build**. Connect your display, cooling fan, USB controller and network. Boot from the USB stick using the board's firmware boot-device menu. Install using the common steps below. Leave the board at stock settings for the initial installation. Guided tuning is available once setup starts.

=== "Mudos Desktop"

    If you only need the launcher on your current Linux desktop, install it from the project checkout with `./desktop/install-desktop.sh --user` and start `~/.local/bin/mudos-desktop`. The desktop app's setup pages let you connect accounts and enter optional keys. The remaining console installation steps apply only when making a separate Mudos console.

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

!!! info "Powered by"
    The console uses [CachyOS](https://cachyos.org/) and the installer provides recovery with [Limine](https://github.com/limine-bootloader/limine) and [Snapper](https://github.com/openSUSE/snapper). Mudos Desktop uses [GTK](https://www.gtk.org/) and [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita).
