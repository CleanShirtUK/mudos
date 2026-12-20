# Choosing your hardware & requirements

Before you begin, decide whether you want a dedicated games console or a launcher on your current desktop.

=== "Generic PC"

    - An x86-64 PC with UEFI boot support, AMD, Intel or NVIDIA graphics, a display and a controller.
    - A drive with at least 48 GiB for the full installation. Allow considerably more room for games. The installer reserves 24 GiB for its offline recovery image.
    - A USB stick large enough for the selected release image and optional setup seed, plus an internet connection for the initial installation.
    - The live installer erases its target drive. Dual-boot alongside an existing OS is in development. Keep your current OS on a different drive or use Mudos Desktop until the dedicated dual-boot installation option is available.

=== "Steam Deck"

    - Steam Deck LCD or OLED and a way to connect a bootable USB stick, such as a USB-C adapter or dock.
    - A charger and a reliable network connection. Back up your Deck's games, saves and other files before replacing the system.
    - Use the Handheld Build. It includes the Deck's built-in controls, display setup and handheld power controls.

=== "ASRock BC-250"

    - A working BC-250 board, suitable power supply, reliable cooling, storage and display connection.
    - A USB controller or compatible Bluetooth adapter, and Ethernet or a supported Wi-Fi adapter.
    - Use the BC-250 Build. Read the community's [hardware guide](https://elektricm.github.io/amd-bc250-docs/getting-started/introduction/) before assembling or tuning your board.

=== "Mudos Desktop"

    - An existing Linux desktop with Python 3, GTK 4 and libadwaita. The desktop app can run the launcher and USB creator without replacing your OS.
    - A removable USB drive if creating a console installer.

## Bring your accounts and game files

Have your Steam, Epic, GOG and other store sign-ins ready. A phone makes most sign-ins easier. For emulation, bring legally obtained copies of your ROMs, BIOS files, system firmware and keys where your emulator requires them. For example, Switch games need your own `prod.keys` and appropriate firmware. See [Emulators, ROMs & BIOS files](../emulation/emulators.md).

!!! warning "Back up before writing anything"
    Flashing the installer destroys the contents of the USB stick. Choosing a drive in the console installer destroys its existing partitions. Check your backups and drive sizes before confirming either step.

[Continue to installation](install.md).
