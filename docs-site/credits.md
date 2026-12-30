# Credits & Open-Source Projects

Mudos is built on the work of a huge community of maintainers, reverse engineers, emulator developers, compatibility testers, artists and volunteers. Thank you to everyone whose work makes a controller-first Linux games console possible.

These are the projects Mudos installs, builds against, integrates or consults, grouped by their role. Commercial services are included where Mudos connects to them. Each project retains its own licensing and terms. Games and their artwork belong to their respective creators.

## OS & graphics

| Project | Contribution |
| --- | --- |
| [CachyOS](https://cachyos.org/) and [Arch Linux](https://archlinux.org/) | Distribution, packages, drivers and hardware profiles. |
| [Linux](https://www.kernel.org/), [Mesa](https://mesa3d.org/) and [Vulkan Loader](https://github.com/KhronosGroup/Vulkan-Loader) | Hardware support and graphics. |
| [Limine](https://github.com/limine-bootloader/limine), [limine-mkinitcpio-hook](https://gitlab.com/Zesko/limine-entry-tool), [limine-snapper-sync](https://gitlab.com/Zesko/limine-snapper-sync) | Start the console and offer earlier system snapshots. |
| [Snapper](https://github.com/openSUSE/snapper), [Btrfs](https://btrfs.readthedocs.io/) / [btrfs-progs](https://github.com/kdave/btrfs-progs) | System snapshots, recovery and storage. |
| [Plymouth](https://gitlab.freedesktop.org/plymouth/plymouth) | Startup splash. |
| [Gamescope](https://github.com/ValveSoftware/gamescope), [Cage](https://github.com/cage-kiosk/cage), [X.Org/Xwayland](https://www.x.org/), [XCB](https://xcb.freedesktop.org/) | Game compositing, installer display and window/input integration. |
| [MangoHud](https://github.com/flightlessmango/MangoHud), [lsfg-vk](https://github.com/PancakeTAS/lsfg-vk) | Performance statistics and frame generation using the player's licensed Lossless Scaling copy. |
| [InputPlumber](https://github.com/ShadowBlip/InputPlumber), [steam-devices](https://github.com/ValveSoftware/steam-devices), [BlueZ](https://github.com/bluez/bluez) | Built-in handheld and external controller support. |
| [Sunshine](https://github.com/LizardByte/Sunshine), [Moonlight](https://moonlight-stream.org/) | Streaming to devices around the home. |
| [FFmpeg](https://ffmpeg.org/) | Multimedia playback and helpers. |
| [NetworkManager](https://networkmanager.dev/), [iwd](https://iwd.wiki.kernel.org/), [iw](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html), [OpenSSH](https://www.openssh.com/) | Network connectivity and remote access. |
| [PipeWire](https://pipewire.org/), [WirePlumber](https://pipewire.pages.freedesktop.org/wireplumber/), [ALSA UCM](https://github.com/alsa-project/alsa-ucm-conf), [Sound Open Firmware](https://www.sofproject.org/) | Sound and hardware audio profiles. |
| [sched-ext (scx)](https://github.com/sched-ext/scx), [RyzenAdj](https://github.com/FlyGoat/RyzenAdj), [power-profiles-daemon](https://gitlab.freedesktop.org/upower/power-profiles-daemon), [Jupiter hardware support](https://gitlab.com/evlaV/jupiter-hw-support), [Jupiter fan control](https://gitlab.com/evlaV/jupiter-fan-control) | Handheld scheduling, power and platform support. |
| [Flatpak](https://flatpak.org/) and [Flathub](https://flathub.org/) | On-demand emulators, games and applications. |

## Store & account tools

| Project | Contribution |
| --- | --- |
| [Aurelia](https://github.com/Drackrath/Aurelia) | Steam library and downloads with native Steam runtime integration where required. |
| [Legendary](https://github.com/derrod/legendary) | Epic Games library and game downloads. |
| [heroic-gogdl](https://github.com/Heroic-Games-Launcher/heroic-gogdl), [Comet](https://github.com/imLinguin/comet) | GOG downloads and Galaxy services. |
| [Xodus / Nexus Backend](https://github.com/domsvoboda/nexus-backend), [Nexus Runtime](https://github.com/domsvoboda/nexus-runtime) | Xbox/Game Pass integration and associated game runtime. |
| [Optima](https://github.com/Starkka15/Optima) | Ubisoft account, catalogue and installation support. |
| [Maxima](https://github.com/Starkka15/Maxima) and the [ArmchairDevelopers Maxima project](https://github.com/ArmchairDevelopers/Maxima) | EA account and game support. |
| [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher), [umu-protonfixes](https://github.com/Open-Wine-Components/umu-protonfixes), [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom), [Proton-CachyOS](https://github.com/CachyOS/proton-cachyos), [Valve Proton](https://github.com/ValveSoftware/Proton), [Wine](https://gitlab.winehq.org/wine/wine) | Compatibility for Windows games and per-game fixes. |
| [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet), [ProtonDB](https://www.protondb.com/), [ShareDeck](https://sharedeck.games/) | Community compatibility and performance data. |

Mudos also connects to [Steam](https://store.steampowered.com/), [Epic Games](https://store.epicgames.com/en-GB/), [GOG](https://www.gog.com/), [Xbox](https://www.xbox.com/), [Battle.net](https://battle.net/), [Ubisoft Connect](https://ubisoftconnect.com/) and [EA](https://www.ea.com/). Their game catalogues, store clients and account services have their own terms.

## Emulation, ports, mods & clients

| Project | Contribution |
| --- | --- |
| [RetroArch](https://github.com/libretro/RetroArch) and [Libretro](https://www.libretro.com/) | Retro gaming frontend, common core interface and thumbnail library. |
| [Mesen](https://github.com/SourMesen/Mesen2), [Snes9x](https://github.com/snes9xgit/snes9x), [Gambatte](https://github.com/libretro/gambatte-libretro), [mGBA](https://mgba.io/), [melonDS](https://melonds.kuribo64.net/), [Mupen64Plus-Next](https://github.com/libretro/mupen64plus-libretro-nx) | Nintendo classic and handheld systems. |
| [Dolphin](https://github.com/dolphin-emu/dolphin), [Dolphin Libretro core](https://github.com/libretro/dolphin), [Azahar](https://azahar-emu.org/), [Cemu](https://cemu.info/), [Eden](https://eden-emu.dev/), [Lichii](https://github.com/zortos293/Lichii) | Nintendo GameCube, Wii, 3DS, Wii U, Switch and Switch 2 emulators. |
| [Beetle PSX HW](https://github.com/libretro/beetle-psx-libretro), [PCSX2](https://pcsx2.net/), [RPCS3](https://github.com/RPCS3/rpcs3), [PPSSPP](https://www.ppsspp.org/), [Vita3K](https://github.com/Vita3K/Vita3K), [shadPS4](https://github.com/shadps4-emu/shadPS4), [Kyty PS5 Native](https://github.com/MastaG/KytyPS5-Native) | PlayStation family emulation. |
| [Genesis Plus GX](https://github.com/ekeeke/Genesis-Plus-GX), [PicoDrive](https://github.com/libretro/picodrive), [Kronos](https://github.com/libretro/yabause), [Flycast](https://github.com/flyinghead/flycast) | Sega systems. |
| [Beetle PCE Fast](https://github.com/libretro/beetle-pce-fast-libretro), [Beetle SuperGrafx](https://github.com/libretro/beetle-supergrafx-libretro) | PC Engine, CD and SuperGrafx cores. |
| [Stella](https://stella-emu.github.io/), [FinalBurn Neo](https://github.com/finalburnneo/FBNeo), [MAME](https://www.mamedev.org/) | Atari 2600 and arcade emulation. |
| [xemu](https://github.com/xemu-project/xemu), [Xenia Canary Linux Native](https://github.com/peerloomllc/xenia-canary), [Xenia](https://github.com/xenia-project/xenia) | Xbox and Xbox 360 emulation. |
| [RomM](https://github.com/rommapp/romm) | Remote ROM, firmware and emulated-save libraries. |
| [Quiver](https://quiverlauncher.com/) / [Quiver Launcher](https://github.com/QuiverLauncher/quiver-launcher) | Native port and recompilation catalogue. |
| [Amnesia: The Dark Descent Redux](https://github.com/OSS-Cosmic/AmnesiaTheDarkDescent), [OpenGorky](https://github.com/m1ome/opengorky), [R.E.L.I.V.E.](https://github.com/AliveTeam/alive_reversing), [Burnout 3 Native](https://github.com/u0rhs/burnout3-native), [WiiCompiled](https://github.com/patchzyy/Wiicompiled) | Native versions with game-specific integration recipes. |
| [ReSkate](https://github.com/Dingo-Shenanigans/ReSkate), [Northstar](https://github.com/R2Northstar/Northstar) | Community client support for skate. and Titanfall 2. |
| [Fusion Fix](https://fusionfix.io/) ([ThirteenAG](https://github.com/ThirteenAG)), [GameBanana](https://gamebanana.com/), [Thunderstore](https://thunderstore.io/), [Steam Workshop](https://steamcommunity.com/workshop/) | Mod catalogues, widescreen/high-FPS fixes and community content. |
| [Xonotic](https://xonotic.org/), [SuperTuxKart](https://supertuxkart.net/), [SuperTux](https://www.supertux.org/), [Neverball](https://neverball.org/), [Extreme Tux Racer](https://sourceforge.net/projects/extremetuxracer/) | Free games with curated Flatpak recipes. |

The teams behind each native port and recompilation in the Quiver catalogue deserve individual credit. The catalogue and game detail links identify the projects and their original releases, including projects whose downloads change over time.

## Saves, metadata, social & UI

| Project | Contribution |
| --- | --- |
| [Ludusavi](https://github.com/mtkennerly/ludusavi), [rclone](https://rclone.org/) | Find saved games and back them up on the console or another computer. |
| [RetroAchievements](https://retroachievements.org/) | Achievement sets and progress for emulated games. |
| [IGDB](https://api-docs.igdb.com/), [SteamGridDB](https://www.steamgriddb.com/), [Libretro thumbnails](https://thumbnails.libretro.com/) | Game information, cover art and images. |
| [Fluxer](https://fluxer.com/), [Discord Social SDK](https://discord.com/developers/docs/social-sdk/index.html) | Friends, direct messages and social integration (Discord support is optional). |
| [Qt 6 / QML](https://www.qt.io/), [SDL3](https://github.com/libsdl-org/SDL), [GTK 4](https://www.gtk.org/), [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita), [PyGObject](https://pygobject.gnome.org/) | Controller-first console and desktop companion, graphical installer and input. |
| [Python](https://www.python.org/), [SQLite](https://www.sqlite.org/), [PyYAML](https://pyyaml.org/), [websockets](https://github.com/python-websockets/websockets), [libqrencode](https://github.com/fukuchi/libqrencode) | Console service, data persistence, network integrations and QR codes. |
| [Inter](https://rsms.me/inter/), [Noto](https://fonts.google.com/noto), [Adwaita icons](https://gitlab.gnome.org/GNOME/adwaita-icon-theme) | Typography and desktop iconography. |

**Saves** can also copy files to your [Google Drive](https://drive.google.com/), [Dropbox](https://www.dropbox.com/), [OneDrive](https://onedrive.live.com/) or another service you set up.

## ASRock BC-250 community stack

The BC-250 is a remarkable example of a community giving hardware a second life. In particular, Mudos uses or builds on:

| Project | Contribution |
| --- | --- |
| [MastaG/linux-cachyos-bc250](https://github.com/MastaG/linux-cachyos-bc250), [MastaG/bc250-emulators](https://github.com/MastaG/bc250-emulators) | BC-250-specific packages, graphics support and emulators. |
| [bc250-collective/bc250_smu_oc](https://github.com/bc250-collective/bc250_smu_oc), [AMD SMU reverse engineering](https://github.com/bc250-collective/amd_smu_reverse_engineering) | Processor tuning and low-level hardware knowledge. |
| [filippor/cyan-skillfish-governor](https://github.com/filippor/cyan-skillfish-governor) | Cyan Skillfish GPU frequency control. |
| [amdgpu](https://docs.kernel.org/gpu/amdgpu/index.html), [umr](https://gitlab.freedesktop.org/tomstdenis/umr), [amdgpu_top](https://github.com/Umio-Yasuno/amdgpu_top) | AMD graphics support, register access and GPU monitoring reference. |
| [stress-ng](https://github.com/ColinIanKing/stress-ng), [memtest_vulkan](https://github.com/GpuZelenograd/memtest_vulkan), [lm-sensors](https://github.com/lm-sensors/lm-sensors) | Stress testing and hardware temperature monitoring. |
| [ananicy-cpp](https://gitlab.com/ananicy-cpp/ananicy-cpp), [CachyOS Ananicy rules](https://github.com/CachyOS/ananicy-rules) | Process prioritization. |
| [BC-250 documentation](https://github.com/elektricm/amd-bc250-docs) | Community guides, experiments and shared knowledge. |

## Build & system tooling

For writing bootable USB installation media on Windows, macOS or Linux, the guide uses [balenaEtcher](https://etcher.balena.io/).

Thank you to maintainers of the additional tools used to make, install, boot and service the system images. These are direct build and system dependencies from the packaging and installer scripts.

- [systemd](https://systemd.io/), [Polkit](https://gitlab.freedesktop.org/polkit/polkit), [mkinitcpio](https://gitlab.archlinux.org/archlinux/mkinitcpio/mkinitcpio), [archiso](https://gitlab.archlinux.org/archlinux/archiso), [Syslinux](https://wiki.syslinux.org/), [efibootmgr](https://github.com/rhboot/efibootmgr), [Arch install scripts](https://github.com/archlinux/arch-install-scripts) and [pacman](https://gitlab.archlinux.org/pacman/pacman) / [pacman-contrib](https://gitlab.archlinux.org/pacman/pacman-contrib).
- [CMake](https://cmake.org/), [Ninja](https://ninja-build.org/), [GCC](https://gcc.gnu.org/), [LLVM / Clang](https://llvm.org/), [GNU Make](https://www.gnu.org/software/make/), [pkgconf](https://github.com/pkgconf/pkgconf), [SDL2 compatibility layer](https://github.com/libsdl-org/sdl2-compat), [Git](https://git-scm.com/), [curl](https://curl.se/), [rsync](https://rsync.samba.org/), [jq](https://jqlang.github.io/jq/) and [zstd](https://github.com/facebook/zstd).
- [e2fsprogs](https://e2fsprogs.sourceforge.net/), [dosfstools](https://github.com/dosfstools/dosfstools), [GNU Parted](https://www.gnu.org/software/parted/), [GPT fdisk](https://sourceforge.net/projects/gptfdisk/), [util-linux](https://github.com/util-linux/util-linux), [usbutils](https://github.com/gregkh/usbutils), [pciutils](https://mj.ucw.cz/sw/pciutils/), [sudo](https://www.sudo.ws/), [linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/) and the AMD/Intel microcode packages.
- [xdotool](https://github.com/jordansissel/xdotool), [xdg-utils](https://gitlab.freedesktop.org/xdg/xdg-utils), [GNOME Keyring](https://gitlab.gnome.org/GNOME/gnome-keyring), [Vulkan tools](https://github.com/KhronosGroup/Vulkan-Tools), [Mesa demos](https://gitlab.freedesktop.org/mesa/demos), [dialog](https://invisible-island.net/dialog/), [Vim](https://www.vim.org/), [GNU nano](https://www.nano-editor.org/), and the X.Org utility projects.

This guide itself is powered by [MkDocs](https://www.mkdocs.org/) and [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/).

The distribution includes additional packages and their dependencies through the CachyOS and Arch repositories. Their package metadata and licenses document the respective upstream authors. For the implementation inventory see the [Mudos repository](https://github.com/CleanShirtUK/mudos), particularly `install.sh`, `desktop/install-desktop.sh`, `builds/`, `recipes/` and `daemon/mudosd/`.
