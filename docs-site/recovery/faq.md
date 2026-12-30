# Troubleshooting & FAQ

## My controller is missing or controls do the wrong thing

1. For a wireless controller, open **System › Console › Controllers › Pair a controller**. Put the controller in pairing mode. You can also plug it in with a cable.
2. In **Controllers**, check each player number. Press **A** on a controller's row to make it vibrate. Under **A and B in Nintendo games**, choose **By letter** to follow the printed letters or **By position** to follow the Nintendo layout. Restart the game to apply the change.
3. For a mouse game, open **Guide › Controls**. Choose **Switch controller type** (which lasts until you close the game) until you see **Keyboard and mouse**. Switch back to **Gamepad** for normal play. [More about controls](../everyday/guide.md).

## No sound or wrong display

Open **Quick settings**. Check **Volume** and, when shown, **Sound output**. Check the TV input and volume. Reconnect the cable or try another one. If the picture failed after an update, see [Recovery and snapshots](snapshots.md).

## A sign-in or download fails

Check **System › Console › Network & Wi-Fi**. Open **System › Accounts and saves › Accounts** and check the name under your store. Choose **Finish Steam sign-in** if shown. For Game Pass, check your subscription and account links. On **Ready to install**, press **Menu** for **Options** and choose **Check for new games**. Check **System › Files and downloads › Downloads** for errors and **System › Console › Storage** for space.

## How does the USB seed protect my accounts?

Mudos Desktop creates `MUDOS-SEED` as a FAT32 partition, which has no per-file Unix ownership or permission protection. When **Pre-seed my accounts** is on, the creator uses the generated six-digit **Console PIN**, scrypt and AES-256-GCM encryption to protect your store and social sign-in tokens and service secrets in `mudos-accounts.enc`. The account names listed before unlocking are service names from the readable bundle header.

Keep the PIN separate from the stick. The console slows repeated attempts after three incorrect PINs. Six digits have only a million possible combinations, so someone with time and a copy of the file could try PINs offline. Leave **One-time stick** turned on to have the installer remove the encrypted file from the USB after copying it. The console deletes its own copy after importing the accounts. File removal is not a secure overwrite of the flash storage. If you lost the PIN, press **Y** for **I don't have it** at **Unlock your accounts**, confirm **Delete them** and sign in on the console.

The Wi-Fi password, time zone and appearance remain readable in `mudos-seed.json` for unattended setup. A stick without a PIN carries no sign-ins or keys, but the addresses of your servers are readable. Keep the stick private and erase it when it is no longer needed.

## Why does Steam ask for two QR codes?

Steam asks twice. **Code 1 of 2** lets Mudos see and download your games. **Code 2 of 2** lets games check with Steam before they start. To approve the second code later, press **X** for **Skip for now** and use **System › Accounts and saves › Accounts › Finish Steam sign-in**. See [Steam sign-in](../games/stores.md#steam-sign-in).

## What happens if I factory restore an older installation?

Check **System › Advanced › Reset**. With a usable copy of the installer, **Reinstall Mudos** restarts into it. Otherwise, **Erase everything** asks twice before clearing local data. See [Erase everything](snapshots.md#erase-everything).

## My EA, Ubisoft or Battle.net game takes a long time to start

This is normal. The publisher's client or licence check runs first, so allow 30 seconds to a minute or more, and longer the first time. For EA games, Mudos also guards against rapid retries: if you see *Three starts in 20 minutes. EA may block this game. Wait or press Play again.*, wait before trying again. If you see *EA has paused access to this game. Try again later.*, stop and retry later. See [Some games take a while to start](../games/stores.md#some-games-take-a-while-to-start).

## Can my store account get banned?

We don't expect it, but we can't rule it out. Mudos uses unofficial community tools that the stores do not support. See [Accounts, risk & AI](../getting-started/safety.md).

## The game will not start, or starts to a black screen

1. For a Game Pass title, check whether **Nexus - Cloud saves › Which save do you want to keep?** is open behind the launch screen and resolve each conflict (if the controller does not focus the buttons, try **Shift+Tab** twice and **Enter** with a keyboard).
2. Read any compatibility note on the game page. A warning can mean anti-cheat will block it, even with the correct account. See [Game Pass and Unsupported badges](../games/stores.md#understand-the-badges) for details on EA Javelin. Check [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) and [ProtonDB](https://www.protondb.com/) for background.
3. On the game's page, choose **More… › Launch options**. Use **Proton version** to try a different version. To clear a game's override, choose **More… › Launch options › Proton version › Default**; for Game Pass, Mudos then prefers the installed Proton-XO build with the most recently modified folder. **Use the recommended settings** applies an optional preset.
4. If you recently installed a mod, select **Mods › Manage installed mods**. Choose the mod, select **Turn off** and try the game again.
5. On an emulated game, check that all required BIOS, firmware and keys are present. See the [emulation guide](../emulation/emulators.md).

## I want to keep my existing OS

Back up the drive first. On **Installation Mode**, choose **Install alongside existing OS** when enabled and review the partition plan before selecting **Install Mudos Alongside**. The installer explains why alongside installation may be disabled on unsupported layouts. **Erase disk and install Mudos** deletes everything on the drive. Use Mudos Desktop if you prefer a launcher on your existing Linux desktop. See [Installing Mudos](../getting-started/install.md) for the full guide.

## Save logs for a bug report

1. Reproduce the problem and note the game, store, hardware model and version shown under **System › Console › About this console**.
2. On the game's page, select **More… › Launch options › Problem log** if available. Turn it on and try to start the game again.
3. Open **System › Advanced › Remote access** and select **Save logs**.
4. Pair your phone or computer under **System › Files and downloads › Files from phone or computer**. In the browser, choose **Files › Logs** and download the saved archive.
5. Review the report and share it with the relevant logs in the **[Mudos Discord](https://discord.gg/AspNDfq5Ku)** (best for quick RC1 testing feedback and compatibility notes) or open a structured [GitHub issue](https://github.com/CleanShirtUK/mudos/issues), along with what you expected, what happened and the steps to reproduce it. Avoid including passwords, account keys or personal information.

!!! info "Powered by"
    The compatibility information draws on [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet), [ProtonDB](https://www.protondb.com/), and the wider compatibility and emulation communities.
