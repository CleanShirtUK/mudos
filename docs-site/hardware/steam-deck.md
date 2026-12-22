# Steam Deck guide

Use the Handheld Build on a Steam Deck LCD or OLED. Its built-in controls, touchscreen, display orientation and power behaviour are set up for the handheld during installation.

## Install Mudos on your Deck

1. **Recommended:** use Mudos Desktop on Linux and select **Handheld Build (Steam Deck)** in USB Stick Creator. The `MUDOS-SEED` partition can carry Wi-Fi, time zone, theme, API keys and Home Saves, with Epic, GOG, EA, Battle.net, Ubisoft Connect, Xbox / Game Pass, Discord and Fluxer sign-ins in the six-digit PIN-encrypted `mudos-accounts.enc` file. Prepare accounts for this stick before flashing, and keep the PIN. With **One-time stick** enabled the installer removes the account bundle from the USB after copying it.
2. Connect the USB through a USB-C adapter or dock, keep the Deck on charge and follow the [installation guide](../getting-started/install.md#boot-and-install). Manual ISO flashing using balenaEtcher, Rufus or `dd` on a suitable host also works, with Wi-Fi and accounts configured on the Deck.
3. At first boot, choose **Get started**. If you pre-seeded accounts, enter the PIN at **Unlock your accounts**. The **Steam** step then offers **Scan the two codes** to approve library access and downloads followed by the background DRM runtime using Steam Guard. The runtime finishes setup silently. Continue through region, any remaining accounts and optional frame generation, then choose **Start playing**. See [Finish first-boot setup](../getting-started/install.md#finish-first-boot-setup).

## Adjust power and display

1. At Home, press **Guide**, or during a game choose **Guide › Quick settings**.
2. Select **Brightness** and adjust it using left/right. The same panel has **Power limit** where supported. A lower limit can extend battery life at the cost of performance.
3. Select **Refresh rate** to cycle the available display targets. Check the game afterwards and choose the target that feels smooth.
4. Use **Performance overlay** to observe the effect of your changes. Change only one option at a time to make differences easy to see.

Display orientation is set automatically by the handheld setup for the LCD and OLED panels. If a screen appears incorrectly oriented, check you installed the Handheld Build and save logs for a report. On supported touch screens, you can use touch to navigate the interface or interact with games where touch is supported.

## Sleep and wake

Press the Deck's power button briefly to sleep, or hold **Guide** and choose **Sleep** when offered. Press Power to wake. If a game fails to resume, return to the Guide and quit it normally if possible, then relaunch it. Use **Restart** or **Power off** from the power menu for a full restart or shutdown.

!!! tip "Check how your game behaves on battery"
    Use the in-game performance overlay and adjust the game's own settings before increasing its power limit. A consistent framerate can be more comfortable than a higher fluctuating one.

!!! info "Powered by"
    [InputPlumber](https://github.com/ShadowBlip/InputPlumber), [Gamescope](https://github.com/ValveSoftware/gamescope), the Steam Deck's [hardware support packages](https://gitlab.com/evlaV/jupiter-hw-support) and [CachyOS](https://cachyos.org/) provide the handheld experience.
