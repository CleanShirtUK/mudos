<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs-site/assets/branding/readme-hero-dark.png">
  <img alt="Mudos" src="docs-site/assets/branding/readme-hero-light.png">
</picture>

# Mudos

Mudos is a controller-first Linux console OS and desktop companion. It combines owned PC games, Game Pass, emulation, native ports and community clients in a shared library, with installation, saves, controls, streaming and system recovery built around the gaming experience.

**[Read the web user guide](https://cleanshirtuk.github.io/mudos/)** · [Read it in this checkout](docs-site/index.md) · **[Discord](https://discord.gg/AspNDfq5Ku)** · [Releases](https://github.com/CleanShirtUK/mudos/releases)

> [!WARNING]
> Mudos is not affiliated with any game store. It uses unofficial community tools, so you connect your store accounts **at your own risk**. Xbox / Game Pass support is **experimental**. Mudos is developed with the help of AI tools. See [Accounts, risk & AI](docs-site/getting-started/safety.md).

> [!NOTE]
> **RC1 testing:** Join the **[Mudos Discord](https://discord.gg/AspNDfq5Ku)** for community feedback, compatibility reports and troubleshooting with logs.

## Targets

| Target | Distribution or app |
| --- | --- |
| Generic x86-64 PC (AMD, Intel, NVIDIA) | CachyOS-based `pc` console image |
| Steam Deck LCD/OLED | `handheld` console image with Deck hardware support |
| ASRock BC-250 | `bc250` console image, guided board-specific tuning and recovery |
| Existing Linux desktop | Mudos Desktop (GTK 4 / libadwaita launcher and USB Stick Creator) |

## Create a Mudos OS installer USB

**We recommend Mudos Desktop on Linux** for all three console builds. Its USB Stick Creator adds a `MUDOS-SEED` partition carrying Wi-Fi, time zone, theme, API keys and Home Saves setup. Sign in to Epic Games, GOG, EA, Battle.net, Ubisoft Connect, Xbox / Game Pass, Discord and Fluxer in the creator's staging area for the new console. The account bundle (`mudos-accounts.enc`) and secret service settings are encrypted with a six-digit PIN. The optional **One-time stick** setting removes the bundle from the USB after the installer copies it.

On first boot, enter that single PIN to import the seeded accounts, then use the dedicated **Steam** step to scan two Steam Guard QR codes in succession (library and downloads, then Valve's background DRM runtime). The runtime sets itself up in the background. This saves entering store credentials with the controller. Manual ISO flashing with balenaEtcher, Rufus or `dd` on a supported host remains available, with Wi-Fi and accounts set up on the console.

See [Installing Mudos](docs-site/getting-started/install.md) for the recommended USB creation and first-boot steps, and [Mudos Desktop](desktop/README.md) for the staging and encryption details.

## Architecture

```text
  Qt Quick console (shell/)                  GTK launcher (desktop/)
      SDL3 / Gamescope                             GTK / libadwaita
              │                                          │
              └──────── JSON-RPC over Unix socket ────────┘
                                      │
                    mudosd (Python / asyncio / SQLite)
             providers · library · jobs · launcher · saves
                                      │
             recipes / store tools / emulators / Proton
                                      │
                console-only system services and helpers
```

| Directory | Responsibility |
| --- | --- |
| [daemon/](daemon/README.md) | Library, provider adapters, accounts, download/launch jobs, compatibility, saves and hardware control. |
| [shell/](shell/README.md) | C++20 / Qt 6.8 QML console UI, gamepads, overlay, window focus, themes. |
| [desktop/](desktop/README.md) | Desktop-mode launcher and USB image writer. |
| [recipes/](recipes/README.md) | Declarative system, port, community-client and emulator configurations. |
| [builds/](builds/README.md) | ISO profiles, graphical live installer, system and recovery layout. |
| `system/` | systemd units, privilege-scoped helpers, game wrapper, Plymouth and hardware integration. |
| `docs/` | Internal architecture and development notes. |
| `docs-site/` | End-user guide source and curated screenshots. |

## Development

Use the repository's development helpers when present in your development checkout.

```sh
./tools/dev.sh test-one test_mods
./tools/dev.sh test
./tools/dev.sh check-py
./tools/dev.sh build-shell
./tools/dev.sh build-shell reconfigure
```

The underlying daemon runner is `python3 -m unittest discover -s tests -q` from `daemon/`. The shell requires Qt 6.8 or later, SDL3, CMake, Ninja, XCB and libqrencode. See the subsystem READMEs for build details. Run the full daemon suite before committing changes. Adding or removing QML requires reconfiguring CMake before building.

For a local documentation preview, create a disposable virtual environment, install the pinned documentation requirements, then serve the site from the repository root.

```sh
python3 -m venv /tmp/mkdocs-venv
source /tmp/mkdocs-venv/bin/activate
pip install -r requirements-docs.txt
mkdocs serve
mkdocs build --strict
```

GitHub Pages builds the guide from `docs-site/`. The workflow validates both `main` and `dev` (plus pull requests) with `mkdocs build --strict` and publishes `main` to GitHub Pages. The generated `site/` is disposable.

## Open-source acknowledgements

Mudos builds on CachyOS and Arch Linux, Gamescope, Qt, SDL, GTK, RetroArch, the emulator communities, Aurelia, Legendary, heroic-gogdl, Comet, Xodus, Optima, Maxima, umu, Proton, Ludusavi, Quiver, Fusion Fix (ThirteenAG), the BC-250 hardware community and many other projects. Their work makes this console possible.

See the **[Credits & Open-Source Projects](docs-site/credits.md)** page for the full categorized project inventory and upstream links.
