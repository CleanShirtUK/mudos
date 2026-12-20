# Game stores, Game Pass & publishers

Connect the stores and accounts you use, install the games you own or can access through Game Pass from Available, and play from Library. Free Flathub games need no store account.

## Sign in

1. On the console, open **System › Accounts**.
2. Choose the store you want. If you see **Sign in**, select it and follow the instructions on screen. Use your phone to scan a QR code if offered, or complete the requested sign-in in the console browser.
3. Return to Accounts and check that the store shows **Signed in as** your account. Your games appear in Available as the stores refresh.
4. Open **Available**, select the store's shelf, then **View All** or press **Y** to search. Open a game and select **Install**. You can follow the download in **Tools › Downloads**.
5. When finished, find it in **Library** and select **Play**.

| Store | What to know | Powered by |
| --- | --- | --- |
| Steam | Some games need Steam's runtime sign-in. Select **Finish Steam sign-in** if offered. Scan its QR code with the Steam app or use the controller as a pointer. | [Aurelia](https://github.com/Drackrath/Aurelia), [Steam](https://store.steampowered.com/) |
| Epic Games | Sign in to Epic with the account that owns your games. | [Legendary](https://github.com/derrod/legendary) |
| GOG | Sign in with your GOG account to access your library. | [heroic-gogdl](https://github.com/Heroic-Games-Launcher/heroic-gogdl), [Comet](https://github.com/imLinguin/comet) |
| Battle.net | Sign in with your Battle.net account to access your games. Complete runtime sign-in if prompted. | [Battle.net](https://battle.net/) |
| Ubisoft Connect | Sign in with your Ubisoft account to access your games. | [Optima](https://github.com/Starkka15/Optima) |
| EA app | Sign in with your EA account to access your games. Check compatibility before downloading. | [Maxima](https://github.com/Starkka15/Maxima) |
| Xbox / Game Pass (Xodus) | Sign in with your Microsoft account for supported PC Game Pass titles. Link publisher accounts for eligible titles. | [Xodus / Nexus Backend](https://github.com/domsvoboda/nexus-backend) |
| Flathub | Find free games and apps in the Flathub shelf. | [Flatpak](https://flatpak.org/), [Flathub](https://flathub.org/) |

!!! tip "If a game is missing"
    Check the signed-in account, then press **X** on Available to refresh. Use **Y** to search by its title. If the store reports a problem, select its retry action when shown.

## Connect Xbox and publishers

Mudos brings supported PC Game Pass catalogues and publisher libraries into Available. A subscription gives access while your membership and the title's availability last. Games you already own through Battle.net, Ubisoft Connect and EA app are available with their respective store accounts. Linking these accounts to Xbox also makes eligible Game Pass titles accessible.

1. Go to **System › Accounts › Xbox / Game Pass (Xodus)** and sign in to the Microsoft account with your Game Pass membership. Follow the requested approval steps.
2. Back in **Accounts**, choose **Battle.net**, **Ubisoft Connect**, or **EA app**. Sign in to the account you want to use with Xbox.
3. When offered, select **Link Xbox to Battle.net**, **Link Xbox to Ubisoft Connect**, or **Link Xbox to EA app**. Follow the account connections page and approve the link for the same Xbox account. Mudos checks the connection automatically. If already linked, follow the on-screen instructions to continue.
4. Complete **Finish [publisher] sign-in** if shown. Where the publisher runtime opens a sign-in window, move the pointer with the left stick and press **A** to click. Complete any publisher-specific account confirmation.
5. Open **Available**. Select your title, open its details and follow **Install** or the linking action offered there.

<figure markdown>
  ![EA app View All page with green Game Pass badges and a red Unsupported badge](../assets/screenshots/available-badges.webp)
  <figcaption>Example entitlement and compatibility badges rendered using sample accounts and games.</figcaption>
</figure>

## Understand the badges

- **Game Pass** (green) means the title is available through the subscription, including eligible games delivered by a linked publisher. Check membership and publisher links if access disappears.
- **Unsupported** (red) means Mudos knows the game cannot run on this console. EA Javelin anti-cheat blocks certain Windows games from launching here. The game page explains the reason before you download.

After the required account setup, supported downloads and updates can run in the background. Some titles need a publisher window for initialization or sign-in. Check **Tools › Downloads** for progress and use the library to play when the download completes.

!!! warning "Anti-cheat compatibility"
    Review the game page before installing. A Game Pass entitlement still depends on game compatibility. Check [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) and [ProtonDB](https://www.protondb.com/) for community reports. For supported community alternatives, see [Community clients](community-clients.md).

## Game compatibility

Some Windows games use Proton. Mudos chooses a suitable version automatically where it can. For advanced fixes, open the game's page and press **Y** for **More…**, then open **Launch options**. See [Troubleshooting & FAQ](../recovery/faq.md) for help with compatibility.

!!! info "Powered by"
    Mudos integrates Battle.net account and runtime support and uses [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom) to run many Windows games. The other store integration projects are listed above.
