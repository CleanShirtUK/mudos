# Welcome to Mudos

![Mudos — Controller-first Linux console OS](assets/branding/readme-hero-dark.png#only-dark){ .mudos-hero }
![Mudos — Controller-first Linux console OS](assets/branding/readme-hero-light.png#only-light){ .mudos-hero }

Mudos OS turns your gaming PC into a controller-first console. Bring your existing PC games, emulation library and native ports together in one place, then play from the sofa, a handheld or another screen in your home.

**[Join the Mudos Discord](https://discord.gg/AspNDfq5Ku)** · [GitHub repository](https://github.com/CleanShirtUK/mudos) · [Releases](https://github.com/CleanShirtUK/mudos/releases)

!!! info "RC1 public testing"
    Mudos is approaching **RC1** and actively looking for testers across standard PCs, Steam Deck and ASRock BC-250. Join the **[Mudos Discord](https://discord.gg/AspNDfq5Ku)** to share compatibility results, report bugs with logs and follow updates.

!!! warning "Before you connect your accounts"
    Mudos is not affiliated with any game store. It uses unofficial community tools, so you connect your accounts **at your own risk**, and Xbox / Game Pass support is **experimental**. Mudos is developed with the help of AI tools. See [Accounts, risk & AI](getting-started/safety.md).

## Choose your Mudos

| Where you play | What to install |
| --- | --- |
| Living-room PC with an AMD, Intel or NVIDIA GPU | Standard PC Build |
| Steam Deck LCD or OLED | Handheld Build (Steam Deck) |
| ASRock BC-250 | ASRock BC-250 Build |

All three builds install the complete CachyOS-based Mudos OS gaming system.

## Mudos Desktop

Mudos Desktop is the companion game launcher and **recommended way to create your Mudos OS installer USB on Linux**. Its USB Stick Creator can prepare Wi-Fi, time zone, theme, API keys and Home Saves on the `MUDOS-SEED` partition, and pre-sign you in to Epic Games, GOG, EA, Battle.net, Ubisoft Connect, Xbox / Game Pass, Discord and Fluxer. Sign-ins are prepared in a staging area for the new console and carried in `mudos-accounts.enc`, encrypted with a six-digit PIN. With **One-time stick** enabled, the installer removes the encrypted bundle from the USB after copying it.

At **Unlock your accounts**, enter your six-digit PIN to copy the accounts from your USB stick. At **Steam**, choose **Scan the codes** and approve them in the Steam app. Choose **Skip for now** to skip both codes or press **X** on the second to finish later. If you made the stick by hand, set up Wi-Fi and sign in on the console.

See [Mudos Desktop installation](getting-started/install.md#installing-mudos-desktop-instead-of-mudos-os) and [make a bootable USB](getting-started/install.md#make-a-bootable-usb).

## Get playing on Mudos OS

1. [Check your hardware and prepare a USB stick](getting-started/requirements.md).
2. [Install Mudos OS and finish setup](getting-started/install.md).
3. [Connect the stores you use](games/stores.md).
4. Open **Ready to install**, select a game you own and install it. When the download finishes, open **Library** to play.

Already installed? Learn the [controller shortcuts](everyday/navigation.md), [send over your ROMs](connected/files.md), or set up [Saves](connected/saves.md).

!!! info "Powered by"
    Mudos brings together [CachyOS](https://cachyos.org/), [Arch Linux](https://archlinux.org/), [Gamescope](https://github.com/ValveSoftware/gamescope), [Qt](https://www.qt.io/) and a community of game, compatibility and emulation projects. See the [full credits](credits.md).
