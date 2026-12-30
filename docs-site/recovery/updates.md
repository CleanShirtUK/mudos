# Keeping Mudos up to date

Mudos and the operating system have separate updates. Game and app updates wait while you play. Choose when to install Mudos and system updates.

## Check and install updates

1. Quit any running game. Open **System › Console › Updates**.
2. Select **Check for updates** and wait for the result.
3. Choose the update you want to install.

| Entry | What it changes |
| --- | --- |
| **Update Mudos** | Console shell, services and store tools. |
| **Update system** | Operating system, drivers and system apps. |

4. Leave the console on during the update. A full-screen update overlay keeps the process uninterrupted while Mudos saves a snapshot, downloads signed **prebuilt** components where available, and installs the update.
5. Wait for the automatic restart or choose **Restart now** if asked. Check **System › Console › About this console › Version** afterwards.

<figure markdown>
  ![Updates page with Update Mudos and Update system](../assets/screenshots/updates.webp)
  <figcaption>The two update choices are independent, with sample release and package counts shown.</figcaption>
</figure>

## Choosing when to get new versions

In **System › Console › Updates**, set **Get early versions** to **Off** (the default) for finished releases — before the first stable v1.0 release, this also receives **release candidates (`-rc`)**. Choose **On** to opt into daily `dev` pre-releases as well.

!!! info "Resilient update checks"
    If GitHub's release API is temporarily rate-limited, Mudos automatically falls back to the repository's public Atom release feed and signed release manifest, keeping full signature verification intact.

## If an update fails

If the console fails to start after an update, Recovery may appear. To try a saved version, see [Snapshots, reset & factory restore](snapshots.md).

!!! warning "Leave power connected"
    Do not switch off the console while updates are applying. An update can take longer than expected if the packages or game files are large.

!!! info "Powered by"
    [CachyOS](https://cachyos.org/), [Arch Linux](https://archlinux.org/), [Snapper](https://github.com/openSUSE/snapper) and [Limine](https://github.com/limine-bootloader/limine) provide the system update and recovery foundations.
