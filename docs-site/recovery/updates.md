# Keeping Mudos up to date

The console can update its own interface and services independently of the operating system and drivers. Games, ports, apps and Proton update in the background when nothing is playing.

## Check and install updates

1. Quit any running game. Open **System › Updates**.
2. Select **Check for updates** and wait for the result.
3. Choose the update you want to install.

| Entry | What it changes |
| --- | --- |
| **Update Mudos** | Console shell, services and store tools. |
| **Update system** | Operating system, drivers and system apps. |

4. Follow the confirmation and leave the console powered on while the update runs. A pre-update snapshot is taken before either update.
5. When **Restart now** appears, follow the prompt to apply the update. Check the version and availability in Updates afterwards.

<figure markdown>
  ![Updates page showing distinct Update Mudos and Update system entries and Stable channel](../assets/screenshots/updates.webp)
  <figcaption>The two update choices are independent, with sample release and package counts shown.</figcaption>
</figure>

## Stable and Dev channels

Under **Advanced** on Updates, highlight **Release channel** and select it to switch between **Stable** (published stable releases) and **Dev** (published prereleases and stable releases). Stable is the sensible everyday choice. Dev gets new features sooner and may expose unfinished changes.

## If an update fails

Mudos checks graphics support during a system update. If a package update breaks required graphics libraries, it attempts an automatic rollback of the affected packages. The console's startup recovery can also fall back to a standard boot option after a failed update. If the new version still gives you problems, use the saved snapshot as described in [Snapshots, reset & factory restore](snapshots.md).

!!! warning "Leave power connected"
    Do not switch off the console while updates are applying. An update can take longer than expected if the packages or game files are large.

!!! info "Powered by"
    [CachyOS](https://cachyos.org/), [Arch Linux](https://archlinux.org/), [Snapper](https://github.com/openSUSE/snapper) and [Limine](https://github.com/limine-bootloader/limine) provide the system update and recovery foundations.
