import QtQuick
import Mudos

// Every store's sign-in: one row each. Steam's own client (some games need
// it) shows up only when it needs signing in again.
// Used by System › Accounts and by first-run setup.
FocusScope {
    id: root
    property var shell
    property bool showLaunchers: false
    // First-run setup: a launcher's own runtime (Ubisoft Connect, Battle.net)
    // is not signed in here; it is heavy Wine setup, done on first play or
    // in System › Accounts. Steam's client sign-in (a QR code) stays.
    property bool deferRuntimes: false
    property Item dialogParent: parent   // full-screen item the confirm dialog covers
    property alias currentIndex: menu.currentIndex
    // The selected row's state, for a DetailPanel beside the list.
    readonly property var currentPanel: (menu.items[menu.currentIndex] || {}).panel || null
    readonly property real listHeight: menu.contentHeight
    implicitHeight: menu.implicitHeight

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: parent.width
        height: Math.min(implicitHeight, parent.height)   // scrolls when given less room
        rowHeight: 96
        focus: true
        items: {
            const rows = []
            const xbox = Backend.providers.find(x => x.id === "xodus")
            const xboxSignedIn = !!(xbox && xbox.account)
            for (const p of Backend.providers.filter(x => x.needsAccount)) {
                const facts = []
                const deferred = root.deferRuntimes && p.id !== "steam"
                if (p.client && p.account) {
                    facts.push({
                        label: p.id === "steam" ? qsTr("For games that need it") : qsTr("Runtime"),
                        value: p.client.signedIn ? (p.client.settingUp ? qsTr("Setting up in the background") : qsTr("Ready")) : deferred ? qsTr("Set up on first play") : qsTr("Needs signing in"),
                        tone: p.client.signedIn ? "good" : deferred ? "" : "warn",
                    })
                }
                // P17: "Not linked" only once a check has said so; until then
                // it is being checked, or the check could not answer.
                const linkKnown = !!(p.xboxLink && (p.xboxLink.linked || p.xboxLink.known !== false))
                if (p.xboxLink && xboxSignedIn) {
                    facts.push({
                        label: qsTr("Xbox Game Pass"),
                        value: p.xboxLink.linked
                            ? (p.xboxLink.gamertag ? qsTr("Linked (%1)").arg(p.xboxLink.gamertag) : qsTr("Linked"))
                            : linkKnown ? qsTr("Not linked")
                            : p.xboxLink.error ? qsTr("Couldn't check: %1").arg(p.xboxLink.error) : qsTr("Checking…"),
                        tone: p.xboxLink.linked ? "good" : linkKnown ? "warn" : p.xboxLink.error ? "bad" : "",
                    })
                }
                facts.push(
                    { label: qsTr("Games"), value: p.account ? Format.number(p.games || 0) : "–" },
                    { label: qsTr("Library"), value: p.refreshing ? qsTr("Updating…") : p.error ? qsTr("Could not update") : p.account ? qsTr("Up to date") : "–",
                      tone: p.error ? "bad" : "" }
                )
                rows.push({
                    text: p.name,
                    subtitle: !p.available ? p.reason : p.account ? qsTr("Signed in as %1").arg(p.account.name) : qsTr("Not signed in"),
                    detail: p.account ? qsTr("Sign out") : p.available ? qsTr("Sign in") : "",
                    enabled: p.available, busy: Busy.text("account:" + p.id),
                    panel: { title: qsTr("Library access"),
                             about: p.account ? qsTr("Install games you own from Available.")
                                  : qsTr("Sign in to see and install the games you own here."),
                             facts: facts,
                             note: p.error ? p.error : "" },
                    action: () => p.account
                        ? confirm.ask(qsTr("Sign out of %1?").arg(p.name), qsTr("Its games leave your library until you sign in again. Installed files stay."),
                                      qsTr("Sign out"), () => Busy.run("account:" + p.id, qsTr("Signing out of %1…").arg(p.name), "library.signOut", { provider: p.id }))
                        : root.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: root.shell, provider: p }),
                })
                if (p.account && p.xboxLink && xboxSignedIn && !p.xboxLink.linked && linkKnown) rows.push({
                    text: qsTr("Link Xbox to %1").arg(p.name),
                    subtitle: qsTr("Connect %1 for Game Pass access").arg(xbox.account.name),
                    detail: qsTr("Link"),
                    panel: { title: qsTr("Xbox Game Pass linking"),
                             about: p.xboxLink.instructions || qsTr("Connect your Xbox account on %1's connections page so Game Pass titles unlock.").arg(p.name),
                             note: qsTr("Mudos checks your connection automatically and returns as soon as Xbox is linked.") },
                    action: () => root.shell.openXboxLinkPage(p, null),
                })
                // A provider's own client some games need (Steam, Battle.net runtime):
                // one more sign-in, offered only when it is missing (signed in, it is
                // just a fact on the row above).
                if (p.client && p.account && !p.client.signedIn && !deferred) {
                    const isSteam = p.id === "steam"
                    rows.push({
                        text: qsTr("Finish %1 sign-in").arg(p.name), busy: Busy.text("client:" + p.id),
                        subtitle: isSteam
                            ? qsTr("A few games need it. One more sign-in, once.")
                            : qsTr("One-time runtime sign-in so Mudos can download and launch games."),
                        detail: qsTr("Sign in"),
                        panel: { about: p.client.why,
                                 note: isSteam
                                     ? qsTr("It stays out of sight: the console starts it when the console starts.")
                                     : p.supportsNativeInstall
                                     ? qsTr("After this one-time sign-in, Mudos downloads and updates games headlessly.")
                                     : qsTr("After this one-time sign-in, Mudos opens installs straight to the game and closes it when done.") },
                        // Steam: a code in the console's own interface (Code 2 of 2).
                        action: isSteam && p.client.qr
                            ? () => root.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: root.shell, provider: p, clientOnly: true })
                            : () => confirm.ask(qsTr("Sign in to the %1?").arg(p.client.name),
                            p.client.why + " " + (isSteam
                                ? qsTr("Its sign-in window opens next: the stick moves the pointer and A clicks. Scanning its QR code with the Steam app is quickest. It closes by itself when you are done.")
                                : qsTr("Its sign-in window opens next: use the left stick as a pointer and A to click. It closes automatically once you are signed in.")),
                            qsTr("Continue"), () => root.openClient(p), false),
                    })
                    // Fallback: Steam's own sign-in window (System › Accounts only).
                    if (isSteam && p.client.qr && !root.deferRuntimes) rows.push({
                        text: qsTr("Use Steam's own sign-in window"), busy: Busy.text("client:" + p.id),
                        subtitle: qsTr("If the code above does not work"),
                        detail: qsTr("Open"),
                        panel: { about: p.client.why,
                                 note: qsTr("Its window opens like a game: the stick moves the pointer and A clicks. It closes by itself once you are signed in.") },
                        action: () => root.openClient(p),
                    })
                }
                // A runtime whose saved login went stale (Ubisoft Connect's
                // remember-me token is single use): sign it in again.
                if (p.client && p.account && p.client.signedIn && p.client.canSignInAgain && !root.deferRuntimes) rows.push({
                    text: qsTr("Sign in to the %1 again").arg(p.client.name), busy: Busy.text("client:" + p.id),
                    subtitle: qsTr("If it asks you to sign in when a game starts"),
                    detail: qsTr("Sign in"),
                    panel: { about: p.client.why,
                             note: qsTr("Its saved sign-in is set aside and comes back if you close the window without signing in.") },
                    action: () => confirm.ask(qsTr("Sign in to the %1 again?").arg(p.client.name),
                        qsTr("Its sign-in window opens next: use the left stick as a pointer and A to click. Guide + X opens the keyboard. It closes automatically once you are signed in."),
                        qsTr("Continue"), () => root.openClient(p), false),
                })
            }
            if (root.showLaunchers) {
                for (const p of Backend.providers.filter(x => x.managedLauncher)) {
                    const installed = !!p.managedLauncher.installed
                    const signedIn = !!p.managedLauncher.signedIn
                    const linkUrl = p.managedLauncher.xboxLinkUrl || ""
                    const action = installed ? qsTr("Open") : qsTr("Set up")
                    rows.push({
                        text: p.name, busy: Busy.text("client:" + p.id),
                        subtitle: !p.available ? p.reason
                                  : installed && signedIn ? qsTr("Signed in, %1 installed").arg(Format.games(p.games || 0))
                                  : installed && xboxSignedIn ? qsTr("Installed. Sign in with Xbox for Game Pass")
                                  : installed ? qsTr("%1 installed").arg(Format.games(p.games || 0))
                                  : xboxSignedIn ? qsTr("Set up automatically on install. Link Xbox for Game Pass")
                                  : qsTr("Setup required"),
                        detail: p.available ? action : "",
                        enabled: p.available,
                        panel: { title: qsTr("Game access"),
                                 about: xboxSignedIn
                                     ? qsTr("For Game Pass titles, sign in with your Xbox account (or link Xbox in account connections). Installed games appear in your library when you close it.")
                                     : qsTr("Sign in and manage downloads in its window. Installed games appear in your library when you close it."),
                                 facts: [
                                     { label: qsTr("Launcher"), value: installed ? qsTr("Installed") : qsTr("Not installed yet"),
                                       tone: installed ? "good" : "" },
                                     { label: qsTr("Account"), value: signedIn ? qsTr("Signed in") : qsTr("Sign in inside launcher"),
                                       tone: signedIn ? "good" : "" },
                                     { label: qsTr("Games"), value: Format.number(p.games || 0) },
                                 ],
                                 note: qsTr("The left stick moves the pointer, A clicks and the right stick scrolls.") },
                        action: () => Busy.run("client:" + p.id, qsTr("Opening %1…").arg(p.name), "library.openLauncher", { provider: p.id }, null,
                                               { recheck: finish => root.shell.recheckRunning(finish) }),
                    })
                    if (xboxSignedIn && linkUrl && !signedIn) rows.push({
                        text: qsTr("Link Xbox to %1").arg(p.name),
                        subtitle: qsTr("Connect your Xbox account (%1) for Game Pass access").arg(xbox.account.name),
                        detail: qsTr("Link"),
                        panel: { title: qsTr("Xbox Game Pass linking"),
                                 about: qsTr("Opens %1's account connections page in the console browser so Game Pass titles unlock in %1.").arg(p.name),
                                 note: qsTr("You can also choose Sign in with Xbox directly inside %1.").arg(p.name) },
                        action: () => root.shell.openPartnerLinkPage(p.id, p.name, linkUrl, null),
                    })
                }
            }
            // Achievements for emulated games: an account, not a store.
            const ra = root.retro
            rows.push({
                text: "RetroAchievements",
                subtitle: ra.signedIn ? "Signed in as " + ra.username
                          : ra.username ? "Signed in as " + ra.username + ": add your web API key" : "Achievements for emulated games",
                detail: ra.username ? "Manage" : "Sign in",
                panel: { about: qsTr("Earn achievements in supported emulated games and see progress on each game's page.") },
                action: () => root.shell.push(Qt.resolvedUrl("RetroAchievementsPage.qml"), { shell: root.shell }),
            })
            // Social: Discord friends & rich presence (#33)
            const disc = root.discordNet
            if (disc) {
                const ready = disc.state === "ready"
                rows.push({
                    text: "Discord",
                    subtitle: ready ? "Signed in, friends & presence active"
                              : "Friends & activity on Discord",
                    detail: ready ? "Connected" : "Sign in",
                    panel: { about: qsTr("See your Discord friends online, read messages, and share what you're playing.") },
                    action: () => root.shell.push(Qt.resolvedUrl("DiscordSignInPage.qml"), { shell: root.shell, network: disc }),
                })
            }
            const fluxer = root.fluxerNet
            if (fluxer) rows.push({
                text: qsTr("Fluxer"),
                subtitle: fluxer.signedIn ? (fluxer.account ? qsTr("Signed in as %1").arg(fluxer.account) : qsTr("Signed in")) : qsTr("Friends and direct messages"),
                detail: fluxer.signedIn ? qsTr("Manage") : qsTr("Sign in"),
                panel: { about: qsTr("See your Fluxer friends, their online status and direct messages.") },
                action: () => root.shell.push(Qt.resolvedUrl("FluxerSignInPage.qml"), { shell: root.shell, network: fluxer }),
            })
            return rows
        }
    }
    property var retro: ({})
    property var discordNet: null
    property var fluxerNet: null
    function loadRetro() { Backend.call("achievements.retroStatus", {}, (r, err) => { if (!err) root.retro = r }) }
    // Discord's entry in a social overview, or null: no entry means this build
    // has no Discord helper, so Discord is not offered. (networks arrives from
    // C++ as a list that is not a JS Array: Array.isArray() is false for it.)
    function networkOf(overview, id) {
        const nets = overview && overview.networks ? Array.prototype.slice.call(overview.networks) : []
        return nets.find(n => n.id === id) || null
    }
    function loadSocial() {
        Backend.call("social.overview", {}, (r, err) => { if (!err) { root.discordNet = root.networkOf(r, "discord"); root.fluxerNet = root.networkOf(r, "fluxer") } })
    }
    Component.onCompleted: { loadRetro(); loadSocial() }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "achievements.retroChanged") root.retro = params
            else if (method === "social.changed") {
                root.discordNet = root.networkOf(params, "discord")
                root.fluxerNet = root.networkOf(params, "fluxer")
            }
        }
    }
    // A store's own client, opened to sign in: it can take a while to appear.
    function openClient(p) {
        Busy.run("client:" + p.id, qsTr("Opening %1…").arg(p.client.name), "library.clientSignIn", { provider: p.id }, null,
                 { recheck: finish => root.shell.recheckRunning(finish) })
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
