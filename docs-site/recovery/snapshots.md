# Snapshots, reset & factory restore

Mudos has several ways to get back to a working console. Use the option that matches your situation.

## Open Recovery

If the console is working, hold **Guide** to open Power and choose **Restart to recovery**. If it will not reach Home, hold **View + Menu** during startup. Recovery can also appear automatically after a failed start.

<figure markdown>
  ![Mudos Recovery menu including Continue to the console, Start an earlier version, Reset the look, and Reset Mudos](../assets/screenshots/recovery.webp)
  <figcaption>The recovery screen gives you a route back to your console.</figcaption>
</figure>

## Try an earlier snapshot

A snapshot is a saved copy of the operating system from before a change, such as an update. Your games and personal files are stored separately.

1. In Recovery, select **Start an earlier version** and choose a snapshot from the available choices. Alternatively, select **Show the boot menu on the next start**, restart, and use a keyboard to press a key while the screen is black. Limine's boot menu offers **Snapshots**. Select the snapshot you want to test.
2. Start the console and check whether your original issue is resolved.
3. Open **System › Updates**. A **Running from Snapshot #…** message confirms which saved system is active. Updates wait while running from a snapshot.
4. Choose **Restore this snapshot permanently** and confirm **Restore and restart** if you want to make that version your regular system. The same action is available in Recovery when started from a snapshot.
5. If you want the original main system back, choose **Return to main system** and confirm the restart.

!!! tip "Theme problems"
    In Recovery, **Reset the look** restores the standard theme. Try this first if the problem started when you switched themes.

## Reset Mudos

For misconfigured preferences, open **System › Show advanced settings › Reset › Reset Mudos**, or select **Reset Mudos** in Recovery. Read the confirmation and choose **Reset and restart**. Setup runs again and resets Mudos preferences such as theme, controls-related defaults and the overlay. Installed games, saves, sign-ins and downloads stay.

## Factory restore

1. Back up saves, screenshots and any other personal files. Verify that your cloud saves have synced.
2. Open **System › Show advanced settings › Reset › Factory restore**, or select **Factory restore** in Recovery.
3. On a fresh installation from an ISO with the updated offline installer, choose **Restart into installer**. At the installer, you can cancel or confirm reinstalling Mudos onto its current drive. Confirming the reinstall erases the installation's personal data and rebuilds the system from the recovery image. The installer updates Limine's boot entries to point to the newly created root filesystem.
4. Older installations, including those with an offline installer captured before the Limine fix, erase in place once the factory reset guard has been installed through an update. Factory restore empties the console user's home and resets Wi-Fi, Bluetooth pairings, remote access and time zone, then starts setup again. An older installation with saved recovery media may still show **Restart into installer** in the confirmation, so back up before confirming the factory restore itself.
5. Follow first-boot setup after the restore.

!!! warning "Factory restore removes local data"
    Games, local-only saves, sign-ins, Wi-Fi networks, paired controllers and preferences can be lost. Saves already backed up to a store cloud or Home Saves stay there. Check your backups before proceeding.

If you install from a newly prepared USB again, Mudos Desktop can [pre-seed your accounts](../getting-started/install.md#make-a-bootable-usb) with a six-digit PIN-encrypted bundle. **One-time stick** removes the encrypted file from the USB after copying it, and first-boot unlock removes the console's copy after import. Keep the remaining readable Wi-Fi/setup seed private. Steam requires two independent Steam Guard approvals for library access and downloads and the background DRM runtime. See [USB seed security and Steam approvals](faq.md#how-does-the-usb-seed-protect-my-accounts).

!!! info "Powered by"
    [Btrfs](https://btrfs.readthedocs.io/), [Snapper](https://github.com/openSUSE/snapper), and [Limine](https://github.com/limine-bootloader/limine) make system snapshots and selection of earlier versions possible.
