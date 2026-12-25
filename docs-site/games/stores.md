# Game stores, Game Pass & publishers

Connect the stores and accounts you use, install the games you own or can access through Game Pass from Ready to install, and play from Library. Free Flathub games need no store account.

!!! warning "At your own risk"
    Mudos connects to stores with unofficial community tools that the stores do not support. We don't expect account problems, but can't rule them out. **Xbox / Game Pass support is experimental** and may break. Read [Accounts, risk & AI](../getting-started/safety.md) before you sign in.

## Pre-seed your accounts when creating the USB

With Mudos Desktop on Linux, enable **Pre-seed my accounts** in the USB Stick Creator's **3. Accounts to Pre-Seed (Optional)** section. Sign in to Epic Games, GOG, EA, Ubisoft, Battle.net and Xbox / Game Pass. Discord and Fluxer are available here too on supported builds. Sign-ins are prepared for the new console and encrypted with a six-digit PIN. Enter the PIN at **Unlock your accounts** on first boot to import them. See [Make a bootable USB](../getting-started/install.md#make-a-bootable-usb).

## Sign in

1. On the console, open **System › Accounts and saves › Accounts**.
2. Select your store and follow its instructions. Scan the code with your phone or sign in on the console when asked.
3. In **Accounts**, check for **Signed in as** followed by your account name. Mudos looks for your games.
4. Open **Ready to install**. Choose a store or press **Y** for **Search**. Select a game and choose **Install**. Check **System › Files and downloads › Downloads** for progress.
5. When finished, find it in **Library** and select **Play**.

| Store | What to know | Powered by |
| --- | --- | --- |
| Steam | Approve the two Steam Guard QR codes for library access and downloads, then the background DRM runtime. Select **Finish Steam sign-in** if you skipped the runtime. | [Aurelia](https://github.com/Drackrath/Aurelia), [Steam](https://store.steampowered.com/) |
| Epic Games | Sign in to Epic with the account that owns your games. | [Legendary](https://github.com/derrod/legendary) |
| GOG | Sign in with your GOG account to access your library. | [heroic-gogdl](https://github.com/Heroic-Games-Launcher/heroic-gogdl), [Comet](https://github.com/imLinguin/comet) |
| Battle.net | Sign in with your Battle.net account to access your games. Complete runtime sign-in if prompted. | [Battle.net](https://battle.net/) |
| Ubisoft Connect | Sign in with your Ubisoft account to access your games. | [Optima](https://github.com/Starkka15/Optima) |
| EA app | Sign in with your EA account to access your games. Check compatibility before downloading. | [Maxima](https://github.com/Starkka15/Maxima) |
| Xbox / Game Pass (Xodus) | **Experimental.** Sign in with your Microsoft account for supported PC Game Pass titles. Link publisher accounts for eligible titles. | [Xodus / Nexus Backend](https://github.com/domsvoboda/nexus-backend) |
| Flathub | Find free games and apps in the Flathub shelf. | [Flatpak](https://flatpak.org/), [Flathub](https://flathub.org/) |

!!! tip "If a game is missing"
    Check your account. On **Ready to install**, press **Menu** for **Options**. Choose **Check for new games**, then press **Y** to search by title. Choose **Retry** if the store reports an error.

## Steam sign-in

At **Steam**, choose **Scan the codes**. Use the Steam app on your phone to scan each code in turn.

1. **Code 1 of 2** lets Mudos see and download your games.
2. **Code 2 of 2** lets games check with Steam when they start. It appears after you approve the first code. Steam finishes setting up in the background after you approve it.

On the second code, press **X** for **Skip for now**. Games that only need the first code can still run. To skip both, select **Skip for now** at **Steam**. Choose **Scan the second code** if you already approved the first. Later, open **System › Accounts and saves › Accounts › Finish Steam sign-in**. If needed, choose **Use Steam's own sign-in window** when offered.

## Connect Xbox and publishers

Mudos brings supported PC Game Pass catalogues and publisher libraries into Ready to install. A subscription gives access while your membership and the title's availability last. Games you already own through Battle.net, Ubisoft Connect and EA app are available with their respective store accounts. Linking these accounts to Xbox also makes eligible Game Pass titles accessible.

1. Go to **System › Accounts and saves › Accounts › Xbox / Game Pass (Xodus)** and sign in to the Microsoft account with your Game Pass membership. Follow the requested approval steps. Embedded sign-in on the console and Mudos Desktop hides passkey support so Microsoft can offer a password, a code or approval in the Authenticator app instead.
2. In **Accounts**, sign in to **Battle.net**, **Ubisoft Connect** or **EA app** with the account you want to use with Xbox.
3. Choose **Link Xbox to Battle.net**, **Link Xbox to Ubisoft Connect** or **Link Xbox to EA app** when offered. Follow the instructions on the publisher's site. Mudos checks the link.
4. Choose **Finish Battle.net sign-in** or **Finish Ubisoft Connect sign-in** if offered. See the instructions below.
5. Open **Ready to install**. Choose a game. If you see **Link Xbox account**, follow the prompts. Select **Install** when ready.

<figure markdown>
  ![EA app games with green Game Pass badges and a red Unsupported badge](../assets/screenshots/available-badges.webp)
  <figcaption>Example entitlement and compatibility badges rendered using sample accounts and games.</figcaption>
</figure>

## Battle.net and Ubisoft Connect runtime sign-ins

Battle.net and Ubisoft Connect may ask you to sign in twice. At **Your accounts**, look for **Set up on first play**. Finish signing in when you start your first game or in **System › Accounts and saves › Accounts**. On Linux, **Also sign in to launcher runtimes** in USB Stick Creator lets you prepare both before installation.

- Move the pointer with the left stick and press **A** to click when the on-screen keyboard is closed. The keyboard opens automatically over Battle.net's login. While it is open, buttons, sticks and touchpad input are captured by the keyboard so they cannot also click the launcher underneath.
- Ubisoft Connect can show a splash and updater first. Wait for the sign-in form. Mudos clicks the email field and opens the on-screen keyboard when the form is ready, or you can open it with **Guide + X**. Use the keyboard's Tab key to move from email to password. Mudos clicks the next login field so it accepts typed input.
- If Ubisoft Connect asks you to sign in again when starting a game, use **Sign in to the Ubisoft Connect runtime again** under **System › Accounts and saves › Accounts**. This sets aside the stale saved sign-in so the login window can open. If you close it without saving a new sign-in, the previous saved sign-in is restored.

## Some games take a while to start

EA app, Ubisoft Connect and Battle.net games, including those from Game Pass, often need **30 seconds to a minute or more** to start. Their publisher's client or licence check has to run before the game does. This is normal, so give it time before you quit.

| Store | Typical time from Play to the game |
| --- | --- |
| EA app | About 30 to 45 seconds |
| Ubisoft Connect | About 55 to 70 seconds |
| Battle.net | Not measured yet. Expect a similar wait. |
| Steam, Epic Games, GOG, Xbox | Usually under 20 seconds |

These times come from one game per store on a single test console. Yours will vary with the game, hardware and connection. The first start after installing or updating a game can take longer, as can any game that opens a publisher's client, whichever store you bought it from. Mudos reminds you on the game's page and while it starts.

## Understand the badges

- **Game Pass** (green) means the title is available through the subscription, including eligible games delivered by a linked publisher. Check membership and publisher links if access disappears.
- **Unsupported** (red) means Mudos knows the game cannot run on this console. EA Javelin anti-cheat blocks certain Windows games from launching here. The game page explains the reason before you download.

After the required account setup, supported downloads and updates can run in the background. Some titles need a publisher window for initialization or sign-in. Check **System › Files and downloads › Downloads** for progress and use the library to play when the download completes.

!!! warning "Anti-cheat compatibility"
    Review the game page before installing. A Game Pass entitlement still depends on game compatibility. Check [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) and [ProtonDB](https://www.protondb.com/) for community reports. For supported community alternatives, see [Community clients](community-clients.md).

## Game compatibility

Some Windows games use Proton. On the game's page, select **More… › Launch options** to change the settings. See [Troubleshooting & FAQ](../recovery/faq.md) for help.

!!! info "Powered by"
    Mudos integrates Battle.net account and runtime support and uses [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom) to run many Windows games. The other store integration projects are listed above.
