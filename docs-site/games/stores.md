# Game stores, Game Pass & publishers

Connect the stores and accounts you use, install the games you own or can access through Game Pass from Available, and play from Library. Free Flathub games need no store account.

!!! warning "At your own risk"
    Mudos connects to stores with unofficial community tools that the stores do not support. We don't expect account problems, but can't rule them out. **Xbox / Game Pass support is experimental** and may break. Read [Accounts, risk & AI](../getting-started/safety.md) before you sign in.

## Pre-seed your accounts when creating the USB

With Mudos Desktop on Linux, enable **Pre-seed my accounts** in the USB Stick Creator's **3. Accounts to Pre-Seed (Optional)** section. Sign in to Epic Games, GOG, EA, Ubisoft, Battle.net and Xbox / Game Pass. Discord and Fluxer are available here too on supported builds. Sign-ins are prepared for the new console and encrypted with a six-digit PIN. Enter the PIN at **Unlock your accounts** on first boot to import them. See [Make a bootable USB](../getting-started/install.md#make-a-bootable-usb).

## Sign in

1. On the console, open **System › Accounts**.
2. Choose the store you want. If you see **Sign in**, select it and follow the instructions on screen. Use your phone to scan a QR code if offered, or complete the requested sign-in in the console browser.
3. Return to Accounts and check that the store shows **Signed in as** your account. Your games appear in Available as the stores refresh.
4. Open **Available**, select the store's shelf, then **View All** or press **Y** to search. Open a game and select **Install**. You can follow the download in **System › Files and downloads › Downloads**.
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
    Check the signed-in account, then press **X** on Available to refresh. Use **Y** to search by its title. If the store reports a problem, select its retry action when shown.

## Steam sign-in

The console's dedicated **Steam** onboarding step tells you up front that games with DRM need two independent Steam Guard approvals. Choose **Scan the codes** and scan both with the Steam app on your phone.

1. **Code 1 of 2** approves Mudos's Steam library and downloads (Aurelia).
2. **Code 2 of 2** approves Valve's background runtime for DRM games. After the first approval, Mudos requests this code directly from Steam and displays it in the same sign-in flow. After the second approval, the runtime finishes its initial download and signs in silently in the background, without a Valve login window.

If you only play Steam games without DRM, the first code is enough. Press **X** for **Skip for now** on the second code, or select **Skip for now** to defer both. You can finish from **System › Accounts › Finish Steam sign-in** once the library account is signed in. If the QR sign-in fails, **Use Steam's own sign-in window** is available there when offered. The **Steam** onboarding step can also offer **Scan the second code** when the first approval is already complete.

## Connect Xbox and publishers

Mudos brings supported PC Game Pass catalogues and publisher libraries into Available. A subscription gives access while your membership and the title's availability last. Games you already own through Battle.net, Ubisoft Connect and EA app are available with their respective store accounts. Linking these accounts to Xbox also makes eligible Game Pass titles accessible.

1. Go to **System › Accounts › Xbox / Game Pass (Xodus)** and sign in to the Microsoft account with your Game Pass membership. Follow the requested approval steps. Embedded sign-in on the console and Mudos Desktop hides passkey support so Microsoft can offer a password, a code or approval in the Authenticator app instead.
2. Back in **Accounts**, choose **Battle.net**, **Ubisoft Connect**, or **EA app**. Sign in to the account you want to use with Xbox.
3. When offered, select **Link Xbox to Battle.net**, **Link Xbox to Ubisoft Connect**, or **Link Xbox to EA app**. Follow the account connections page and approve the link for the same Xbox account. Mudos checks the connection automatically. If already linked, follow the on-screen instructions to continue.
4. Complete **Finish [publisher] sign-in** if shown. See the runtime sign-in instructions below.
5. Open **Available**. Select your title, open its details and follow **Install** or the linking action offered there.

<figure markdown>
  ![EA app View All page with green Game Pass badges and a red Unsupported badge](../assets/screenshots/available-badges.webp)
  <figcaption>Example entitlement and compatibility badges rendered using sample accounts and games.</figcaption>
</figure>

## Battle.net and Ubisoft Connect runtime sign-ins

These Windows clients may require their own one-time runtime sign-in in addition to library access. The heavy Wine setup is deferred during onboarding, where the account panel shows **Set up on first play**. Complete the runtime sign-in at first play when required or use **System › Accounts** later. You can optionally prepare both clients on the Linux desktop using **Also sign in to launcher runtimes** in USB Stick Creator.

- Move the pointer with the left stick and press **A** to click when the on-screen keyboard is closed. The keyboard opens automatically over Battle.net's login. While it is open, buttons, sticks and touchpad input are captured by the keyboard so they cannot also click the launcher underneath.
- Ubisoft Connect can show a splash and updater first. Wait for the sign-in form. Mudos clicks the email field and opens the on-screen keyboard when the form is ready, or you can open it with **Guide + X**. Use the keyboard's Tab key to move from email to password. Mudos clicks the next login field so it accepts typed input.
- If Ubisoft Connect asks you to sign in again when starting a game, use **Sign in to the Ubisoft Connect runtime again** under **System › Accounts**. This sets aside the stale saved sign-in so the login window can open. If you close it without saving a new sign-in, the previous saved sign-in is restored.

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

Some Windows games use Proton. Mudos chooses a suitable version automatically where it can. For advanced fixes, open the game's page and press **Y** for **More…**, then open **Launch options**. See [Troubleshooting & FAQ](../recovery/faq.md) for help with compatibility.

!!! info "Powered by"
    Mudos integrates Battle.net account and runtime support and uses [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom) to run many Windows games. The other store integration projects are listed above.
