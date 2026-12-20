# Troubleshooting & FAQ

## My controller is missing or controls do the wrong thing

1. Try a wired connection, or use **Guide › Quick settings › Bluetooth** to scan for your controller and pair it. From Home, press Guide directly to open Quick settings.
2. Open **System › Controllers** to review player assignment and button matching. For Nintendo-style and Xbox-style controllers, choose the control matching that feels appropriate for the game.
3. If the game is designed around a mouse, open **Guide › Controls** and try **KB/M Emulation**. For normal controller play, switch to **Gamepad**. [More about controls](../everyday/guide.md).

## No sound or wrong display

Open Quick settings and check volume and the sound output. Check your TV or monitor input and its own volume. Reconnect the display cable or try a known-working cable. If you recently updated and the picture is now broken, see [Recovery and snapshots](snapshots.md). If using a BC-250, check its [community hardware guide](https://elektricm.github.io/amd-bc250-docs/) for board-specific display and sound advice.

## A sign-in or download fails

Check **System › Network & Wi-Fi**. Go back to **Accounts**, check whether the store is signed in, and complete any **Finish … sign-in** action shown. For Game Pass, verify the subscription and publisher account link. Refresh Available using **X** and check **Tools › Downloads** for errors or retry actions. Check **System › Storage** for free space.

## The game will not start, or starts to a black screen

1. Read any compatibility note on the game page. **Unsupported** can mean anti-cheat will block it, even with the correct account. See [Game Pass and Unsupported badges](../games/stores.md#understand-the-badges) for details on EA Javelin. Check [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) and [ProtonDB](https://www.protondb.com/) for background.
2. On a compatible game's details page, press **Y** for **More…** and select **Launch options**. For a Windows game, try the recommended settings first. If its community recommends a specific Proton build, choose **Proton version** there. Use **Use the recommended settings** to undo custom settings.
3. If you recently installed a mod, try disabling it under **Mods › Manage installed mods** and relaunch the game.
4. On an emulated game, check that all required BIOS, firmware and keys are present. See the [emulation guide](../emulation/emulators.md).

## I want to keep my existing OS

Dual-boot installation is in development. The current live installer erases the selected drive. Use Mudos Desktop if you need a launcher on your existing Linux desktop while waiting. See [Installing Mudos](../getting-started/install.md) for the latest guide.

## Save logs for a bug report

1. Reproduce the problem and note the game, store, hardware model and version shown under **System › About this console**.
2. For a game launch problem, open **More… › Launch options › Problem log** if available, enable it and reproduce the launch problem.
3. Open **System › Show advanced settings › Remote access** and select **Save logs**.
4. Pair your phone or computer with **Files from phone or computer**. In the browser, select **Files › Logs**, then download the saved archive.
5. Review the report and attach relevant logs to a [Mudos issue](https://github.com/CleanShirtUK/mudos/issues), along with what you expected, what happened and the steps to reproduce it. Avoid including passwords, account keys or personal information.

!!! info "Powered by"
    The compatibility information draws on [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet), [ProtonDB](https://www.protondb.com/), and the wider compatibility and emulation communities.
