# Snapshots, reset & factory restore

Mudos has several ways to get back to a working console. Use the option that matches your situation.

## Open Recovery

Open **System › Advanced › Reset › Restart to recovery** and choose **Restart**. If the console cannot reach Home, hold **View** and **Menu** as it starts. After a failed start, the console may open Recovery automatically.

<figure markdown>
  ![Recovery menu with options to start the console, try an earlier version or reset settings](../assets/screenshots/recovery.webp)
  <figcaption>The recovery screen gives you a route back to your console.</figcaption>
</figure>

## Try an earlier snapshot

A snapshot is a copy of the system saved before a change. You can try one for a single start.

1. In Recovery, choose **Start an earlier version**. Select a copy and choose **Yes, restart**. To use Limine, select **Restart and show the start menu**, then **Yes, restart**. Press a key while the screen is black and choose a snapshot.
2. Start the console and check whether your original issue is resolved.
3. Open **System › Console › Updates**. Look for **Earlier version running** and check the number under **Earlier version**. Updates wait until you choose which version to use.
4. To keep this copy, select **Keep this version**, then **Keep and restart**. In Recovery, choose **Keep this version**, then **Yes, keep it and restart**.
5. To return, choose **Go back to the latest version**. Select **Restart** in **Updates** or **Yes, restart** in Recovery.

!!! tip "Theme problems"
    In Recovery, choose **Use the standard theme** if the problem started when you changed themes.

## Reset settings

Open **System › Advanced › Reset › Reset settings** or select **Reset settings** in Recovery. Choose **Continue**, then **Reset and restart**. Setup runs again. Your games, saves, sign-ins and downloads stay. On a BC-250, this resets the cores, speeds and fan too.

## Erase everything

1. Back up your saves, screenshots and other personal files. Check that you can open your backups.
2. Open **System › Advanced › Reset** or go to Recovery. Read the warning for the option shown.
3. If you see **Reinstall Mudos**, choose it. Select **Restart** in Reset or **Yes, restart** in Recovery. The installer asks before erasing data. Cancel there to keep your data or confirm to install Mudos again.
4. If you see **Erase everything**, Mudos can clear local data and run setup on the installed version. Select **Continue**, then **Erase everything and restart** when you are ready to lose that data.
5. Follow first-boot setup after the restore.

!!! warning "Erase everything removes local data"
    This clears games, local saves, accounts, Wi-Fi networks, paired controllers and settings. Copies already saved online or on a computer at home stay there. Check your backups first.

If you install from a newly prepared USB again, Mudos Desktop can [pre-seed your accounts](../getting-started/install.md#make-a-bootable-usb) with a six-digit PIN-encrypted bundle. **One-time stick** removes the encrypted file from the USB after copying it, and first-boot unlock removes the console's copy after import. Keep the remaining readable Wi-Fi/setup seed private. Steam requires two independent Steam Guard approvals for library access and downloads and the background DRM runtime. See [USB seed security and Steam approvals](faq.md#how-does-the-usb-seed-protect-my-accounts).

!!! info "Powered by"
    [Btrfs](https://btrfs.readthedocs.io/), [Snapper](https://github.com/openSUSE/snapper), and [Limine](https://github.com/limine-bootloader/limine) make system snapshots and selection of earlier versions possible.
