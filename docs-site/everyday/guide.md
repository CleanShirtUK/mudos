# In-game guide, performance & controls

## Open the Guide while playing

1. Start an installed game from **Library**.
2. Press **Guide** on your controller. The Guide opens over the game.
3. Select **Quick settings**, **Controls** or **Game settings** when offered. Choose **Resume** or press **B** to return. **Quit game** closes the game and lets Mudos copy your saves.

<figure markdown>
  ![In-game Guide overlay with Resume, Quick settings, Controls and Quit game](../assets/screenshots/guide.webp)
  <figcaption>The Guide gives you access to common settings without leaving the game.</figcaption>
</figure>

## Quick settings and performance

Open **Quick settings** from the Guide or press **Guide** at Home. Press left or right to adjust **Volume** or **Brightness**. Press **X** on **Wi-Fi** or **Bluetooth** to switch it on or off. On supported handhelds, adjust **Power limit** and **Refresh rate**.

To enable an FPS counter or more detail, select **Performance overlay** in Quick settings. For a default view, go to **System › Appearance and display › Performance overlay** and choose the level you want. If you see lower framerates after changing a setting, revert it and try again.

### Frame generation

1. Open **System › Appearance and display › Frame generation**.
2. Sign in to Steam and make sure your account owns Lossless Scaling. Select **Install Lossless Scaling** if offered.
3. Set **Frames shown**, **Quality** and **Use less graphics power**. On the game's page, choose **More… › Frame generation › On**.
4. Start the game. Use **Quick settings › Frame generation** to cycle through the available settings when shown.

Mudos draws extra frames between the ones your game makes. The game may look smoother, but it can take longer to react to a button press.

!!! info "Powered by"
    [MangoHud](https://github.com/flightlessmango/MangoHud) draws the performance overlay, and [lsfg-vk](https://github.com/PancakeTAS/lsfg-vk) brings Lossless Scaling frame generation to Mudos.

## Choose controls for a game

1. While playing, open **Guide › Controls**.
2. Choose **Remap gamepad** to rebind buttons, triggers, sticks or rapid-fire **turbo** on the fly for that game (great for emulators and games without their own remap menu). Options under **Gyro, trackpads and paddles** are enabled automatically when your connected controller supports them.
3. Choose **Switch controller type** to try another mode (**Gamepad** or **Keyboard and mouse**). The choice lasts **Until you close the game**.
4. Check the button diagram. Select **Use this mode for this game** to save the choice.
5. Choose **Edit keyboard and mouse mapping** to bind controller buttons or sticks to keys and mouse clicks. Select **Save**.
6. Use **Use the recommended mode** in Controls to return to the automatic choice.

<figure markdown>
  ![Controls overlay with gamepad diagram and per-game control actions](../assets/screenshots/controls.webp)
  <figcaption>The diagram labels each action for the current profile.</figcaption>
</figure>

## Multiplayer and emulator settings

Connect controllers before you play. In **System › Console › Controllers**, check each player number. Press **A** on a controller's row to identify it by vibration. Under **A and B in Nintendo games**, choose **By letter** to follow the printed letter or **By position** to use the Nintendo layout. Start the game after changing this setting.

Switch games using Eden can open their own controller-selection pop-up. Confirm the players and controller type in the game's prompt. If it needs a mouse, use the Guide pointer shortcut (**Guide + right stick**, **A** to click). Once the pop-up closes, focus returns to the game. If a player is missing, quit, connect the controllers and launch again.

For supported emulated games, choose **Guide › Game settings** to adjust graphics, screen layout or other options offered for that emulator. Settings available vary by system. See [Emulators, ROMs & BIOS files](../emulation/emulators.md).

!!! info "Powered by"
    [SDL3](https://github.com/libsdl-org/SDL), [Gamescope](https://github.com/ValveSoftware/gamescope), and [Eden](https://eden-emu.dev/) support controller input, overlays and Switch emulation.
