# Round 2 console UI review

Reviewed against the BC-250 library using Liquid and Blades. The pass covered
the shell's top-level spaces, pages, dialogs, overlays and boot/recovery
surfaces. The expanded pass captured 73 checkpoints per theme at 1920×1080.
It included simulated dialogs and setup steps. The preview opens audit
pages without a transition so Liquid renders the requested page before
capture. Source review covers states that need a live sign-in, another
device, unusual hardware or a destructive action. The installer and
Desktop application use separate interfaces.

The 2026-12-18 follow-up passed local shell builds for Store and game pages
(`356ed53`) and settings/utility pages (`b5c5475`). Both commits are on `dev`.
Controller navigation and visual checks on the console are still due.

## Findings by screen

| Screen | Finding and disposition |
|---|---|
| Recently played / Home | Blades printed the game name and source twice and left a large hole below the artwork. The list now owns the title and the preview owns artwork and play history. Removed the fade that left a fragment of the next row. Liquid's full-width art is worth keeping. Its status line and card badges can both say that a game was just installed. |
| Library, Available, Browse, grouped shelves and letter jump | Browse let the button hints cover the bottom of a card row. The grid now ends above the hints and scrolls the selected card into view. A cropped next shelf can suggest scrolling in Available. Blades covers and shelf previews were unexpectedly empty in places because Qt lacked WebP decoding. Installed the image-format package and verified covers loaded. |
| Store, search, store listing, store game and native versions | Loading fills a large blade with a spinner and a line of promotional copy. Use available shelf data as soon as it arrives and show a specific unavailable state when a source fails. Store and Available can explain their different jobs in the empty state. The Store now publishes shelves as each source returns, caches successful sources independently and offers X to retry named unavailable sources. Available reports and retries failed sources, including native ports. Repetitive introductions were removed. |
| Game details, About this game, artwork and achievements | Compatibility duplicated implementation detail next to the plain verdict. Game details now retain the verdict and hide the emulator name there. Portal's richer media and a game with no media need distinct layouts: the sparse case should reflow, and movie controls and tall artwork should keep a reserved hint band. No-media descriptions now use a readable text width, media-only previews center, and full-screen media reserves its hint band. Artwork previews show the type and position while loading or unavailable. |
| Game launch options, version selection and game links | Use the player's terms for the game version. Keep low-level launch arguments in the existing advanced setup flow. Game links now show a console error with A to retry and B to return to the game. |
| Guide and power | Blades has a metal face, curved labelled edge, header and foot band. These are the reference for adjacent Blades panels. Liquid's overlay should retain separation from bright game art. Device-wide controls belong in Quick settings. A game's own actions belong next to Resume and Quit. Sleep and restart were reviewed without triggering them. |
| Quick settings and its Wi-Fi, Bluetooth and Downloads subviews | The previous Blades panel was a flat dark tile grid with a coloured outline and pill hints. It now uses a metal blade, aligned rows and a footer. Liquid retains its tiles. The footer owns the actions. Removed the sentence that repeated what the panel and hints already said. Test restoring focus after a network prompt and after leaving the last scroll row. |
| Game settings | Each choice has a short description and timing help. The Guide shows the saved choice and the value in use when they differ. The system defaults screen shows when a game has its own choice. Restart appears for pending settings that need it and asks for confirmation. Blades uses the same metal structure as Quick settings. An unreachable Home Saves destination now gives a toast only when a game has a local profile. |
| Controls and mapping editor | The old diagram was a rectangle with repeated "Game input" labels. The original front-view illustration shows a generic asymmetric controller, with dynamic button glyphs and keyboard mappings alongside it. Native mode explains passthrough once. The editor now uses its aside for mapping guidance; the focused row owns its selected value. |
| Friends space, Friends page, Guide Friends and chat | Recents repeated the same friend in the status sections. Each friend now appears once. The in-game Blade uses a metal face and an aligned list. At Home the aside sometimes repeats the name and status already visible on the left. It earns its space when it gives game ownership, message count or activity. The keyboard and reply states need a long-message pass. |
| Guide achievements | The header repeated completion as a fraction, percentage and bar. It now keeps the count and bar. Match the Guide metal, keep entire rows visible and ensure an expanded description fits a compact screen. Real locked/hidden/unlocked samples need verification. |
| Toasts, notices, confirmations, choices, pairing and keyboard | Blades toasts were dark outlined boxes over a brushed background. They now use a metal face, compact edge and readable dark lettering. Removed explanatory toasts from Home Saves and Streaming that covered the same text on the page. Review long notices against the footer and a four-digit PIN against bright scenes. Keyboard and large sheets warrant their own contrast pass. |
| Tools, System, About and settings subpage frame | Too many sparse pages use the same tall two-column shell. Use the right side for details that change with the selection. Group short settings on one screen. Liquid's bright waves crossed left-side text in the utility tabs. Added a veil to those tabs. |
| Network, Controllers, Appearance | Network now has one offline instruction and reports scan failures beside the connection details. Controllers show assignment and mapping guidance in their aside without repeating the profile name or selected setting. Appearance's two themes and colour choices are discoverable. Reserve help for when choosing a theme or colour changes something the player needs to know. |
| Storage and Downloads | Storage retains one free/capacity summary beside the device and installation details. Downloads give title, job stage/progress and source their own lines so long titles cannot crowd the status. |
| Accounts, QR sign-in, Discord, sign-in forms and web sign-in | Accounts now shows the active identity in the row and keeps library access, update status and sign-in benefits in the aside. Keep phone sign-in and on-console input equally discoverable. Live account approvals and third-party sign-in content require separate fixtures. |
| Home Saves, Cloud Saves, RetroAchievements and metadata keys | Several side panels read like help pages. Start with connection status and actions, keep setup help near the entry point, and show previous sync and pending conflict only when available. Removed redundant Home Saves entry toast. The consent and conflict flows still need live fixtures. |
| Streaming, remote access and files from phone | Keep one instruction beside the relevant PIN, QR or key field. A standalone action with no whole-page counterpart need not claim half the screen. Removed the Streaming entry toast. In-game streaming was left untouched under the console's existing test restrictions. |
| Updates, compatibility tool versions, frame generation and performance overlay | Updates, Proton, frame generation and performance overlay asides now retain system details and setting impact while the rows show the selected values. |
| BC-250 Hardware, guided tuning, test progress and results | Keep current temperatures and test stage prominent when running. Distinguish configured value, measured value and the next action. Long build IDs and hardware rows need a narrow-window pass. No tuning values were applied. |
| Time zone, setup, library setup and boot | Setup now uses concise welcome and network guidance, removes the duplicate time-zone selection, and clears setup progress and store counts when library setup completes. First-boot resume after a power cycle remains a real-image check. |
| No controller, launch/closing covers, reset and recovery | Pairing guidance should occupy a predictable safe area. Launch and closing need one stage, with a detail only when the action takes time. Recovery keeps its intentionally plain standalone layout. Cancel/failure and live destructive recovery were reviewed from source. |

## Games opened on the BC-250

Foreground means the game owned the expected gamescope window and stayed
there through the sample. Ten games reached the foreground. The second
pass captured game frames from PlayStation, PS2, Nintendo DS and native
PC. These are short launch and Guide-capability checks.

| Game | Result and opportunity |
|---|---|
| Super Mario World (SNES) | Foreground. Integer scaling and smoothing are meaningful. Save, load, rewind and a CRT display filter are stronger priorities here than resolution multipliers. |
| Apotris (GBA) | Foreground. A repeatable target for validating snapshots and fast-forward in a disposable profile. |
| Mario Kart DS (Nintendo DS) | Foreground. The old Guide showed only scaling toggles. Added stacked, side by side, larger top screen and top-only choices. Swap screens and touch/pointer access are candidates for the live Guide. |
| Crazy Taxi (Dreamcast) | Foreground. Higher internal resolution helps the 3D scene. Added optional widescreen. The wider scene still needs a game-specific visual check. |
| 007: Agent Under Fire (GameCube) | Foreground. Internal resolution and safe originals-first aspect handling matter. Save slots and controller calibration are candidates. |
| Crash Bandicoot 2: Cortex Strikes Back (PlayStation) | Foreground. Added internal resolution and optional polygon wobble reduction. Check those choices against other PlayStation titles with geometry or texture issues. |
| Burnout 3: Takedown (PS2) | Foreground. The old menu offered resolution and aspect only. Added blending accuracy, anisotropic filtering, renderer and readback accuracy, with internal resolution up to 6×. Defaults match the installed PCSX2 release for the new settings. |
| Skate 3 (PS3) | Foreground. Keep resolution scale and the compatibility switch for missing effects. Shader stutter and save-state support need independent checks. |
| Crash Team Racing Nitro-Fueled (Switch) | Stopped before launch. The console reported missing Switch system keys. |
| Portal (native PC) | Foreground. Controller mapping and pointer access are relevant. Game settings should list capabilities the title actually exposes. |
| Braid (Windows via Proton) | Foreground. Keep controller, performance overlay, frame generation when supported and capture actions consistent with native PC titles. |

On the installed Blades build, a virtual pad opened the Guide during
Burnout 3, navigated Game settings, and returned to play. The installed
PS2 configuration recorded the new renderer, blending, filtering,
readback and resolution defaults. A graphics comparison after changing
each setting is still due.

## Which actions belong in the Guide

Start with what the player wants to do. **Game settings** is for persistent
display and performance changes. **Controls** is for how the pad plays the
game. A separate **Save states** action can show three numbered slots with
timestamps and a clear overwrite/restore confirmation wherever the console can
verify the operation. In-game saves and cloud saves remain their own flows.

Fast-forward, screen swap and disc changes are useful near Resume when the
running game supports them. Widescreen, graphics API and shader or accuracy
options should appear only when the running title and hardware can use
them. Pause, quit, performance display and eventual capture actions
can keep the same location across systems. Frame advance, debug actions,
core menus and backend-specific shortcuts belong outside the normal Guide.

The radial menu provided a starting list for save/load, slots,
fast-forward, screen swap and disc actions. Verified blending and texture
settings came from the supported PS2 runtime and are expressed in Mudos's
own terms. The isolated Apotris run reached the core but failed to create
a state through the attempted shortcuts and command interfaces. Save
states remain a candidate until Mudos can verify save and restore per
supported runtime, including while the game is paused and when a state
is incompatible. [EmuDeck hotkeys](https://emudeck.github.io/controls-and-hotkeys/steamos/hotkeys/), [PCSX2 graphics settings](https://pcsx2.net/docs/configuration/general/), [Libretro network commands](https://docs.libretro.com/development/retroarch/network-control-interface/).

## Applying changes during play

The Guide freezes the game while it is open. Changes with a live control
take effect when the player resumes. Use the running process to verify that
the control changes the requested setting in both directions. Keep the saved
choice for later launches and compare it with the choices the current process
received. The restart action waits for save sync and any provider cleanup
before launching again.

| Game or runner | Timing for the current options |
|---|---|
| PlayStation 2 | Aspect ratio and hardware-rendered internal resolution apply on resume. The BC-250 ran an isolated Burnout 3 instance on PCSX2 2.8.2. The displayed aspect changed to 16:9 and the rendered size went from 640×448 to 1280×896 and back without restarting. Software internal resolution, renderer, anisotropic filtering, blending accuracy and readbacks require a new launch from the Guide. The game database can clamp blending at startup. [PCSX2 2.8.2 graphics hotkeys](https://github.com/PCSX2/pcsx2/blob/v2.8.2/pcsx2/GS/GS.cpp), [Game database blending rules](https://github.com/PCSX2/pcsx2/blob/v2.8.2/pcsx2/GameDatabase.cpp). |
| RetroArch systems | Integer scaling and smooth scaling apply on resume across the cores Mudos launches. Verified with Apotris on the BC-250. The console build sends changes over the running process's stdin and waits for a reply. If the console build is unavailable, the distribution build uses the saved settings at launch. [RetroArch 1.22.2 command list](https://github.com/libretro/RetroArch/blob/v1.22.2/command.h). |
| Nintendo DS | Screen layout applies on resume. Checked on Mario Kart DS in the normal launch flow and with the wider, larger-top and top-only layouts in an isolated run. |
| Dreamcast | Internal resolution and widescreen apply on resume. Checked with Crazy Taxi. Widescreen uses the core's exact enabled and disabled values. [Flycast core options](https://github.com/flyinghead/flycast/blob/e88b0ced2243/shell/libretro/libretro_core_options.h). |
| PlayStation and PSP | Internal resolution applies on resume. The PlayStation's polygon-wobble setting applies on resume as well. Checked with Crash Bandicoot 2 and Marvel Nemesis. [PPSSPP runtime options](https://github.com/hrydgard/ppsspp/blob/13ffe2873f06/libretro/libretro.cpp), [Beetle PSX core](https://github.com/libretro/beetle-psx-libretro/blob/ea14d6a877f8/libretro.c). |
| GameCube and Wii | Internal resolution applies on resume. Agent Under Fire and Wii Sports Resort switched to 2× and kept running in the normal BC-250 Vulkan session. The console build keeps its own shader compiler symbols private so the core can use its compiler. A native port runs with its own graphics settings. [Dolphin runtime options](https://github.com/libretro/dolphin/blob/3aac3f052f73/Source/Core/DolphinLibretro/Main.cpp). |
| Atari 2600 | TV filters apply on resume. Verified Off, Composite and S-Video in Yars' Revenge. The preset numbers now match their displayed names. [Stella filter handling](https://github.com/stella-emu/stella/blob/7.0/src/emucore/EventHandler.cxx). |
| Xbox and Wii U | Internal scale on Xbox and aspect on Wii U use the launch configuration. xemu and Cemu expose these changes inside their own interfaces. Mudos still needs a direct way to call them. [xemu display controls](https://github.com/xemu-project/xemu/blob/v0.8.140/ui/xui/main-menu.cc), [Cemu display settings](https://github.com/cemu-project/Cemu/blob/main/src/gui/wxgui/GeneralSettings2.cpp). |
| PS3, PS4 and PS5 | PS3 resolution scale and write-colour-buffers use a launch config. PS4's frame-rate counter and PS5's output resolution use startup options. The sweep found no verified direct control for these choices. [shadPS4 startup flags](https://github.com/shadps4-emu/shadPS4/blob/v.0.21.0/src/main.cpp). |
| Switch, Switch 2, 3DS, Vita and Xbox 360 | Resolution, shader cache, renderer and vsync use startup settings on the systems that offer them. The sweep found no verified direct control for those choices. Switch keys and game fixtures for the new systems are tracked in the [round 2 follow-up](uat-round-2-new-scope.md). |
| Native Linux, Proton through Steam/Epic/GOG or sideloaded Windows games, locally installed Game Pass games, and ports | The runtime, compatibility options, launch arguments and environment are selected when the game starts. The existing controller mode remains available during play. Frame generation uses the shared restart when it needs to load its layer. An already active frame-generation layer can change its multiplier during play. |

## Controller illustration

The built-in ImageGen tool generated `shell/assets/controller-front.png`
from this prompt.

> Original product illustration for a controller-only game console's Controls reference screen. Create one unbranded modern matte charcoal game controller with conventional asymmetric analog-stick layout. Exact face-on orthographic front view, perfectly level, strict bilateral outer silhouette symmetry, studio product-render realism, restrained soft silver rim lighting and physically plausible injection-molded surface texture. Standard control topology: left analog stick upper-left, d-pad lower-left, right analog stick lower-right near the centre, four unmarked dark round face buttons in a diamond at the upper right, two small horizontal menu buttons to either side of a plain small centre guide button. Both top shoulder bumper and trigger seams discernible, include the full handles. Controls must be clear, aligned and normal looking. Place it large and centered with tight even margins, landscape around 3:2. Real alpha background, no floor, backdrop, cast shadow beyond silhouette, writing, letters, icons, UI labels, logos, decoration, packaging or manufacturer-specific elements. The gamepad will be presented at 550 display pixels wide with real dynamic labels outside it.
