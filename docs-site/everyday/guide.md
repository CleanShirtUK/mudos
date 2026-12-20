# In-game guide, performance & controls

## Open the Guide while playing

1. Start an installed game from **Library**.
2. Press **Guide** on your controller. The Guide opens over the game.
3. Choose **Quick settings**, **Controls**, or, for supported emulators, **Game settings**. Choose **Resume** or press **B** to return to the game. **Quit game** closes it and lets save syncing run.

<figure markdown>
  ![In-game Guide overlay with Resume, Quick settings, Controls and Quit game](../assets/screenshots/guide.webp)
  <figcaption>The Guide gives you access to common settings without leaving the game.</figcaption>
</figure>

## Quick settings and performance

Open **Quick settings** from the Guide, or press **Guide** at Home. Adjust sound, Wi-Fi, Bluetooth and other available settings. Use left/right to adjust sliders and **A** to change the selected toggle. Handhelds have brightness, power and refresh controls where available.

To enable an FPS counter or more detail, select **Performance overlay** in Quick settings. For a default view, go to **System › Performance overlay** and choose the level you want. If you see lower framerates after changing a setting, revert it and try again.

### Frame generation

1. Open **Tools › Frame generation** (under System in Liquid and Blades).
2. Sign in to Steam and make sure your account owns Lossless Scaling. Select **Install Lossless Scaling** if offered.
3. When ready, choose **For every game** or leave it off and set a per-game preference. Choose a **Multiplier**, **Motion quality** and **Performance mode** that suit your hardware.
4. Start a game and use the **Frame generation** tile in Quick settings when available.

Generated frames can smooth motion. Start with a game that already runs comfortably, and compare how it feels with the effect on and off.

!!! info "Powered by"
    [MangoHud](https://github.com/flightlessmango/MangoHud) draws the performance overlay, and [lsfg-vk](https://github.com/PancakeTAS/lsfg-vk) brings Lossless Scaling frame generation to Mudos.

## Choose controls for a game

1. While playing, open **Guide › Controls**.
2. Choose **Switch mode for this session** until the controller works the way you want. **Gamepad** passes normal controller inputs. **KB/M Emulation** maps the sticks and buttons to keyboard and mouse actions.
3. Look at the controller diagram to see what each button does. Select **Use this mode for this game** to remember the choice.
4. Choose **Edit this game's mapping**. Highlight a button or stick, press **A** to change it, and choose the desired action. Choose **Save custom controls**.
5. Use **Use the recommended mode** in Controls to return to the automatic choice.

<figure markdown>
  ![Controls overlay with gamepad diagram and per-game control actions](../assets/screenshots/controls.webp)
  <figcaption>The diagram labels each action for the current profile.</figcaption>
</figure>

## Multiplayer and emulator settings

Connect all controllers before launching the game. Open **System › Controllers** to review player assignments and button matching. In-game, choose the title's multiplayer mode and use Gamepad mode for normal controller input.

Switch games using Eden can open their own controller-selection pop-up. Confirm the players and controller type in the game's prompt. If it needs a mouse, use the Guide pointer shortcut (**Guide + right stick**, **A** to click). Once the pop-up closes, focus returns to the game. If a player is missing, quit, connect the controllers and launch again.

For supported emulated games, choose **Guide › Game settings** to adjust graphics, screen layout or other options offered for that emulator. Settings available vary by system. See [Emulators, ROMs & BIOS files](../emulation/emulators.md).

!!! info "Powered by"
    [SDL3](https://github.com/libsdl-org/SDL), [Gamescope](https://github.com/ValveSoftware/gamescope), and [Eden](https://eden-emu.dev/) support controller input, overlays and Switch emulation.
