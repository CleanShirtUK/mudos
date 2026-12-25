# Emulators, ROMs & BIOS files

Mudos combines emulated games with your PC library, so you can find and launch them from the same controller-driven interface. Use ROMs, firmware and keys you obtained from your own games and hardware.

RomM is a self-hosted ROM manager and web server you can run on a home server, NAS (network-attached storage) or another PC. It stores your retro games, BIOS and firmware files, and saves in one place, so Mudos can browse your collection and download what it needs on demand. If you are new to RomM, follow its [official setup documentation](https://docs.romm.app/).

## Option 1 — Connect your RomM library

1. On your RomM server, open **Administration › Client API Tokens**. Create a token for this console and choose **Pair** to get a code.
2. On Mudos, open **System › Accounts and saves › Accounts › RomM** and sign in.
3. Enter **Server address** and the **Pairing code (or the token itself)**. If your server has a different address on your home network, enter **Address at home (optional)**.
4. Complete sign-in before the code expires. If that happens, generate a fresh code in RomM and try again.
5. Open **Ready to install** and browse the system shelves. Select the game and install it. Mudos fetches your files and sets up the appropriate emulator. Locate it in Library once ready.

!!! tip "Keep your collection on RomM"
    Mudos can also fetch the emulator's required files from RomM when the matching firmware is present there. Emulated saves can sync with RomM.

## Option 2 — Send your own files directly

1. Open **System › Files and downloads › Files from phone or computer**.
2. Pair the device containing the ROM files using the QR or pairing code. See the [file transfer tutorial](../connected/files.md).
3. From the browser's **Send files** tab, upload your game files. Choose the system when an extension is shared by multiple platforms.
4. To provide BIOS or firmware, choose **BIOS / firmware** and send the correct files. You can also manage them in **Files**.
5. After the console sorts the Inbox, go to Ready to install and install the game. If Mudos reports a missing BIOS, key or firmware, send that file and retry.

### Switch example

For Switch games, supply your console's `prod.keys` (and `title.keys` for titles that need it), plus appropriate Switch firmware. The Switch recipe directs these to `switch/keys` and `switch/firmware` in the BIOS folder. Firmware ZIPs are supported. Keep Switch 2 files separate using the corresponding `switch2` folders or the correct RomM platform.

## Supported systems

The bundled recipes cover the following platforms. Extra emulators may download on demand. Compatibility varies with the game, hardware and emulator version. Newer platforms are experimental, particularly PS4, PS5 and Switch 2.

| Systems | Emulator or core |
| --- | --- |
| Nintendo NES / Famicom Disk System, SNES, Game Boy / Color / Advance, DS, Nintendo 64 | Mesen, Snes9x, Gambatte, mGBA, melonDS, Mupen64Plus-Next (RetroArch) |
| Nintendo GameCube and Wii, 3DS, Wii U, Switch, Switch 2 | Dolphin (RetroArch core), Azahar, Cemu, Eden, Lichii |
| PlayStation, PlayStation 2, PlayStation 3, PSP | Beetle PSX HW, PCSX2, RPCS3, PPSSPP |
| PlayStation Vita, PlayStation 4, PlayStation 5 | Vita3K, shadPS4, Kyty PS5 (BC-250) |
| Sega Master System, Game Gear, Mega Drive / Genesis, Mega-CD / Sega CD, 32X, Saturn, Dreamcast | Genesis Plus GX, PicoDrive, Kronos, Flycast |
| PC Engine / TurboGrafx-16, PC Engine CD, SuperGrafx | Beetle PCE Fast, Beetle SuperGrafx |
| Atari 2600, arcade | Stella, FinalBurn Neo or MAME |
| Xbox, Xbox 360 | xemu, Xenia Canary |

## Adjust a game's emulator settings

Launch the game, press **Guide**, and open **Game settings** if available. Depending on the emulator, you may find graphics resolution, screen looks, display layout and other options. Change one at a time and check how the game runs. Use [Controls](../everyday/guide.md) to adjust keyboard/mouse mapping or normal gamepad mode.

!!! info "Powered by"
    [RomM](https://github.com/rommapp/romm), [RetroArch](https://www.retroarch.com/), [Dolphin](https://github.com/dolphin-emu/dolphin), [PCSX2](https://pcsx2.net/), [RPCS3](https://github.com/RPCS3/rpcs3), [Eden](https://eden-emu.dev/), [Azahar](https://azahar-emu.org/) and many other emulator teams make this possible. Find every bundled emulator and core in [Credits](../credits.md).
