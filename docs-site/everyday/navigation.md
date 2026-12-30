# Navigating the console

Mudos is designed to be used with a controller. Move with the D-pad or left stick, press **A** to select and **B** to go back. Follow the button hints along the bottom of the screen, which change depending on the page and connected controller.

## Home, Library, Ready to install and Store

Use **LB / RB** to move between the main sections.

| Section | What you can do |
| --- | --- |
| **Home** | Open recent games. **A** opens the game's page. **X** plays, resumes or installs the game. |
| **Library** | Games installed on your console's disk right now, ready to play. Browse them by source or system. |
| **Ready to install** | Find games from your stores and libraries. Select **Remade classics** for new versions that use your own game files. |
| **Store** | Browse, discover or buy games you do not own yet, and find new or free titles for which you do not have the files yet. |
| **Friends** | See activity and friends from connected services. |
| **System** | Manage controllers, accounts, storage, updates and appearance. |
| **System › Files and downloads** | Send files to the console and check downloads. |

!!! tip "Where should I look for a game?"
    Open **Library** to play something installed right now. Open **Ready to install** to download a game you already have access to. Open **Store** to discover or acquire new games.

<figure markdown>
  ![Mudos Home showing recently played game cards](../assets/screenshots/home-liquid.webp)
  <figcaption>Home, captured from the console shell with example library data.</figcaption>
</figure>

<figure markdown>
  ![Mudos Library showing installed games and source filters](../assets/screenshots/library.webp)
  <figcaption>Library groups your installed games. Select a card for its game page.</figcaption>
</figure>

## Search everything available

1. Move to **Ready to install**.
2. Press **Y** for **Search**. Enter a title on the keyboard.
3. Choose a result to open its details. Select **Install** or press **X** on an eligible game.
4. If a game is missing, press **X** to refresh **Library**, **Ready to install** or **Store** (or press **Menu** for **Options › Check for new games**).

## Manage installed games

- **Move between drives:** Open a game's page and choose **More… › Move to another drive** when an external drive or SD card is connected. If a game's drive is disconnected later, its card says so and blocks uninstalling until you reconnect it.
- **Duplicate ROM titles:** When several ROMs scrape under the same name, the game's detail page shows its original **ROM file** name so you can tell hacks, regions and revisions apart.

## Choose a theme

1. Open **System › Appearance and display › Appearance**.
2. Highlight **Liquid** for a translucent, flowing look or **Blades** for a console-style blade layout.
3. Press **A** for **Use theme**. Press **B** for **Done**.

<figure markdown>
  ![Mudos Home in the Blades theme](../assets/screenshots/home-blades.webp)
  <figcaption>Blades Home, rendered offscreen. The appearance of live lighting can differ on your TV.</figcaption>
</figure>

## Shortcuts worth remembering

| Input | Action |
| --- | --- |
| **Guide** (the controller's centre/home button) | Quick settings at Home, Guide menu in a game. |
| **Hold Guide** | Power menu with **Restart**, **Turn off** and **Sleep** where supported. |
| **Hold Guide + move right stick** | Move a pointer in a game. Press **A** to click. Release Guide to return to regular controls. |
| **Guide + X** | Toggle the on-screen keyboard. |

!!! tip "Keyboard and mouse games"
    Use the [in-game Controls menu](guide.md) to choose and save a control profile for the game.

!!! info "Powered by"
    [Qt Quick and QML](https://www.qt.io/), [SDL3](https://github.com/libsdl-org/SDL), and [Gamescope](https://github.com/ValveSoftware/gamescope) make the living-room interface and controller input possible.
