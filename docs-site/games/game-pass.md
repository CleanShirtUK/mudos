# Xbox Game Pass & external publishers

Mudos brings supported PC Game Pass catalogues and publisher libraries into Available. A subscription gives access while your membership and the title's availability last. Launch support depends on the game.

## Connect Xbox and publishers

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
- **Unsupported** means Mudos knows the game cannot run on this console. EA Javelin anti-cheat blocks certain Windows games from launching here. The game page explains the reason before you download.

After the required account setup, supported downloads and updates can run in the background. Some titles need a publisher window for initialization or sign-in. Check **Tools › Downloads** for progress and use the library to play when the download completes.

!!! warning "Anti-cheat compatibility"
    Review the game page before installing. A Game Pass entitlement still depends on game compatibility. Check [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) and [ProtonDB](https://www.protondb.com/) for community reports. For supported community alternatives, see [Community clients](community-clients.md).

!!! info "Powered by"
    [Xodus / Nexus Backend](https://github.com/domsvoboda/nexus-backend) handles Xbox and its catalogues, [Optima](https://github.com/Starkka15/Optima) helps with Ubisoft and [Maxima](https://github.com/Starkka15/Maxima) helps with EA. Mudos integrates Battle.net account and runtime support and uses [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) for compatibility.
