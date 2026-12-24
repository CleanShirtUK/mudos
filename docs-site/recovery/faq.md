# Troubleshooting & FAQ

## My controller is missing or controls do the wrong thing

1. Try a wired connection, or use **Guide › Quick settings › Bluetooth** to scan for your controller and pair it. From Home, press Guide directly to open Quick settings.
2. Open **System › Controllers** to review player assignment and button matching. For Nintendo-style and Xbox-style controllers, choose the control matching that feels appropriate for the game.
3. If the game is designed around a mouse, open **Guide › Controls** and try **Keyboard and mouse**. For normal controller play, switch to **Gamepad**. [More about controls](../everyday/guide.md).

## No sound or wrong display

Open Quick settings and check volume and the sound output. Check your TV or monitor input and its own volume. Reconnect the display cable or try a known-working cable. If you recently updated and the picture is now broken, see [Recovery and snapshots](snapshots.md). If using a BC-250, check its [community hardware guide](https://elektricm.github.io/amd-bc250-docs/) for board-specific display and sound advice.

## A sign-in or download fails

Check **System › Network & Wi-Fi**. Go back to **Accounts**, check whether the store is signed in, and complete any **Finish … sign-in** action shown. For Game Pass, verify the subscription and publisher account link. Refresh Available using **X** and check **System › Files and downloads › Downloads** for errors or retry actions. Check **System › Storage** for free space.

## How does the USB seed protect my accounts?

Mudos Desktop creates `MUDOS-SEED` as a FAT32 partition, which has no per-file Unix ownership or permission protection. When **Pre-seed my accounts** is on, the creator uses the generated six-digit **Console PIN**, scrypt and AES-256-GCM encryption to protect your store and social sign-in tokens and service secrets in `mudos-accounts.enc`. The account names listed before unlocking are service names from the readable bundle header.

Keep the PIN separate from the stick. The console slows repeated attempts after three incorrect PINs. Six digits have only a million possible combinations, so someone with time and a copy of the file could try PINs offline. Leave **One-time stick** turned on to have the installer remove the encrypted file from the USB after copying it. The console deletes its own copy after importing the accounts. File removal is not a secure overwrite of the flash storage. If you lost the PIN, choose **No PIN** at **Unlock your accounts**, confirm **Delete them** and sign in on the console.

The Wi-Fi password, time zone and appearance remain readable in `mudos-seed.json` for unattended setup. If you did not enable account pre-seeding, the service keys and Home Saves information are readable too. Keep the stick private and erase it when it is no longer needed.

## Why does Steam ask for two QR codes?

Mudos accesses the Steam library and downloads through Aurelia. Steam games with DRM also check Valve's own background Steam runtime, which needs an independent Steam Guard approval. In the **Steam** setup step, **Code 1 of 2** authorizes the library, then **Code 2 of 2** authorizes the DRM runtime. Valve's client sets itself up silently in the background after the second approval. You can choose **Skip for now** if you only need games without DRM, and complete **Finish Steam sign-in** in Accounts later. See [Steam sign-in](../games/stores.md#steam-sign-in).

## What happens if I factory restore an older installation?

After updating to a version with the factory reset guard, older installations erase local user data and reset in place, even if they have an older offline recovery image. This avoids a boot failure caused by stale Limine root references during reinstall. Fresh installations from updated ISOs with the boot-entry fix can reinstall from the on-disk recovery partition. Both paths return to first-boot setup. See [Factory restore](snapshots.md#factory-restore) before resetting.

## My EA, Ubisoft or Battle.net game takes a long time to start

This is normal. The publisher's client or licence check runs first, so allow 30 seconds to a minute or more, and longer the first time. See [Some games take a while to start](../games/stores.md#some-games-take-a-while-to-start).

## Can my store account get banned?

We don't expect it, but we can't rule it out. Mudos uses unofficial community tools that the stores do not support. See [Accounts, risk & AI](../getting-started/safety.md).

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
3. Open **System › Advanced › Remote access** and select **Save logs**.
4. Pair your phone or computer with **Files from phone or computer**. In the browser, select **Files › Logs**, then download the saved archive.
5. Review the report and attach relevant logs to a [Mudos issue](https://github.com/CleanShirtUK/mudos/issues), along with what you expected, what happened and the steps to reproduce it. Avoid including passwords, account keys or personal information.

!!! info "Powered by"
    The compatibility information draws on [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet), [ProtonDB](https://www.protondb.com/), and the wider compatibility and emulation communities.
