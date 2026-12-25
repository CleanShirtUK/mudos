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

4. Leave the console on during the update. Mudos tries to save a copy of the current system first.
5. Choose **Restart now** if asked. Check **System › Console › About this console › Version** afterwards.

<figure markdown>
  ![Updates page with Update Mudos and Update system](../assets/screenshots/updates.webp)
  <figcaption>The two update choices are independent, with sample release and package counts shown.</figcaption>
</figure>

## Choosing when to get new versions

In **System › Console › Updates**, set **Get early versions** to **Off** for finished versions. Choose **On** to try early versions too. They may have more faults.

## If an update fails

If the console fails to start after an update, Recovery may appear. To try a saved version, see [Snapshots, reset & factory restore](snapshots.md).

!!! warning "Leave power connected"
    Do not switch off the console while updates are applying. An update can take longer than expected if the packages or game files are large.

!!! info "Powered by"
    [CachyOS](https://cachyos.org/), [Arch Linux](https://archlinux.org/), [Snapper](https://github.com/openSUSE/snapper) and [Limine](https://github.com/limine-bootloader/limine) provide the system update and recovery foundations.
