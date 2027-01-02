# Changelog draft

## Testers needed: HDR

We've built HDR support but couldn't test it, because we don't have an HDR display. If you have one, please try it: open a game, then More..., Launch options, HDR. Tell us your display, the console you use, the game, whether HDR came on, and whether the colours and menus looked right. HDR is off unless you turn it on.

## New

- A new look for every screen.
- The same bar on every screen, so Home, Installed, Owned, Store, search, friends and settings are always there.
- Every menu now works the same way: categories on the left, choices on the right.
- LB and RB switch between the areas in the bar.
- Liquid has been rebuilt: the same layout as Neubrutalism, with glass only on what you have chosen and on menus that open over the page.
- Blades has been rebuilt: curved metal blades in six colours, and every game in a list with its picture and details beside it. Left and right turn the blades, A opens a category and B goes back. A game's page and the store's pages open on the blade they came from, and Power is at the end of Settings.
- Crossbar has been rebuilt: solid grey icons over a slow band of silk, near black or in the colour of the month. Categories, lists and settings slide as one piece, settings and a game's page open beside the cross, and choices slide in from the right.
- Search in the bar now looks through your own games and every store together.
- GameMode now runs with your PC games by default, except on handhelds, where it uses more battery. Turn it on or off for each game in Launch options.
- Choose the resolution of a connected display in Display and sleep. It goes back by itself if you don't confirm it.
- Power has its own button in the bar, and its own page in the in-game menu.
- Choose how the sidebar in Installed, Owned and Store groups your games, in Options.
- Starting a game while another runs now offers to close the first one for you.
- Each game can be played as a gamepad or as a keyboard and mouse, and each keeps its own mapping.
- Conversations with friends show older messages as you scroll up, as far back as each service allows.
- SteamGridDB and IGDB can be turned on and off separately.
- Uninstall lets you choose what goes: the game, its ports, or everything.
- Change version lists every version in one place, including those not installed.
- Ports and recomps: Check for files looks on the console, in the inbox and on RomM for the file a port needs. You can also send it from a phone or computer with a short address that no longer runs out after 30 minutes.
- Games have square icons, used in lists and notices. Change one in Artwork.
- Mudos can be used with a keyboard and mouse alone: the hints name keys while you use them. Q and E are LB and RB, X and Y are themselves, M is Menu and V is View. Any key or click closes the No controller screen.
- PS5 games: open the emulator's own menu from Game settings in the in-game menu.
- The files Mudos prepares for a port are in a visible folder, mudos-roms, so a port's own file picker can find them.
- Adults-only games are hidden in the Store. Show them in Accounts.
- A web browser: in the in-game menu, in quick settings and in Search. It keeps bookmarks, finds a guide for the game you are playing, and shares its sign-ins with the stores.
- When a game has a Linux and a Windows version, Mudos asks which to install. Change version lists both, so you can switch later.
- Downloads has its own icon in the bar, with the progress beside it.
- A game's files are downloaded once: a port uses the copy you play in an emulator, and the emulator uses the port's.
- BC-250: one button puts the factory graphics cores back or turns them all on.
- Crossbar shows a game's background once you rest on it, and its in-game menu has Controls and Game settings.
- PlayStation 4 packages (`.pkg`) from RomM and ports are unpacked automatically using pinned Orbis 0.6.0, merging updates and sharing one unpacked copy between shadPS4 and ports. Encrypted retail packages are explained plainly and originals are kept.
- Post-processing (formerly Frame generation) uses MAKO Renderer v5.9.0 by default with `lsfg-vk` kept as a fallback (never both in one game). Exposes Fixed and Adaptive frame generation, scaling, Anti-Lag, GPU Headroom, HDR quality, built-in MAKO Shaders (vkBasalt), and a per-game ReShade filter browser searching GameBanana and GitHub.
- itch.io store: enabled by default with Mudos's registered OAuth app and pinned Butler (`linux-amd64-head`), launching games inside Mudos's game scope with adult-game tagging and cookie cleanup on sign-out.
- Amazon Games store: backed by pinned Nile v1.2.0, with web sign-in, library sync, installs/updates/uninstalls, and Proton launches using `fuel.json` and Amazon SDK environment variables.
- Mudos Desktop: add non-Steam games from installed apps or by browsing for any Linux/Windows executable or archive (`Ctrl+N`, link in place or copy into Mudos).
- Mudos Desktop Big Picture Mode: launch `mudos-shell --desktop` from the Desktop launcher, hiding console-only settings and replacing Power with Exit Big Picture.
- Apps section on Home (View / `Apps ›`): opens the built-in Web browser alongside YouTube, Twitch, Plex, Jellyfin, Spotify (with Widevine check), Internet Archive, and custom web apps.
- BC-250: opt-in experimental hibernate (never sleep) in Settings › BC-250 hardware, with BIOS backup, automatic recovery on a failed wake, safe boot entry, save flushing, and optional Wake with USB controller for wired controllers and 2.4 GHz USB receivers on the blue USB 3.0 ports (Bluetooth cannot wake the BC-250).
- Android apps (Waydroid): opt-in toggle and preflight check in Apps, listing installed Waydroid apps when enabled.
- OpenBNet: opt-in read-only preview (`openbnet.enabled`); Battle.net stays the default.

## Fixed

- EA: more games install, including Peggle and others that were "not in library", and older 32-bit games such as Burnout Paradise Remastered start.
- New releases in Store show their covers.
- Long game names wrap instead of being cut off.
- The Sunshine page no longer scrolls by itself.
- The BC-250's graphics cores page reads the cores on boards it refused before, and says what went wrong if it can't.
- Options in Store opens again for everyone.
- Up and down work at once in Crossbar's in-game menu.
- Leaving the power menu no longer starts the game behind it again.
- The performance overlay is now one setting for each game, the same in the in-game menu and on the game's page.
- Identify controller shakes only the controller you chose, and controllers show their Bluetooth name.
- Long lists keep your place when you close a submenu.
- Notifications no longer cover a code you need to scan.
- Store descriptions no longer show codes in place of some characters.
- Refresh rate in the in-game menu now changes the display.
- The power limit you choose on a handheld is set again after a restart.
- Unselected game cards across Home, Installed, Owned, and Store now darken clearly (`0.48`) so the focused card stands out.
- Top bar now has even separator padding after Power, tighter time/network icon spacing, a spinning indicator while a download starts, and LB/RB navigation through **Apps**, **Downloads**, and a fullscreen **Power** view.
- **Apps** is now a top-level tab next to **Store** for non-game Android apps (with clear Waydroid setup status), installable Flatpak utility/media apps, web apps, and the **Web browser** (which now fills the viewport with a nav-styled control bar and is no longer inside the Guide).
- **Post-processing** now holds all MAKO controls directly in the in-game Guide and Game Manage, with a standalone **Frame generation** toggle separate from its multiplier, nested multi-select checkmark **Shaders & filters**, and Settings Performance overlay folded in.
- Webview-only stores (itch.io, Amazon Games, Epic, GOG) now offer a single-use LAN **Phone QR sign-in** relay alongside the on-console browser.
- Cloud save status on Game Detail now reflects native cloud sync (Steam Cloud, Xbox Cloud, EA, Ubisoft, Battle.net, Epic, GOG) instead of permanently showing "Saves not synced".
- Fixed EA Peggle launch, hidden Steam client notification audio, RomM + port uninstall options, itch.io OAuth scope, ReShade GameBanana preset search, Xodus Game Pass eligibility errors, Dead by Daylight achievements, BC-250 Btrfs/efivar hibernate setup, on-screen keyboard hint overflow/duplicates, Launch screen title wrapping and B-to-cancel, Guide right-panel opacity, Mudos Desktop Add Game + `mudos-shell` install, and Big Picture Mode windowing, Power menu, Social, and Bluetooth auto-pair suppression.

## Changed

- The buttons at the foot of the screen sit in one bar, and LB and RB say where they go.
- The battery is one icon with the percentage inside.
- The screen for no connected controller shows only what you need: the state of the search and a code to scan.
- Volume and brightness: press A, change them with left and right, then confirm.
- Storage shows your drives side by side, with the games on the one you choose.
- Remote access and phone pairing are one page, with one list of devices.
- Power and sleep is now part of Display and sleep.
- Fan-made PC versions are now called Ports and recomps.
- Library is now Installed, and Ready to install is now Owned. Downloads is in Owned.
- System is gone. Everything is in Settings, in smaller categories that are easier to find. Many settings have clearer names, and your choices are kept.

## Removed

- Sharpness, Graphics mode, Widescreen and Screen look in Launch options for emulated games. They had no effect. Use Game settings while you play instead.
