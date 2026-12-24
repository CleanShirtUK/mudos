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
    // First-run setup: the way on is the last row too, not only a button.
    property bool offerContinue: false
    signal continued()
    property Item dialogParent: parent   // full-screen item the confirm dialog covers
    property alias currentIndex: menu.currentIndex
    // The selected row's state, for a DetailPanel beside the list.
    readonly property var currentPanel: (menu.items[menu.currentIndex] || {}).panel || null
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
            if (Backend.providersError) rows.push({
                text: qsTr("Couldn't list your stores"),
                subtitle: Backend.providersError,
                detail: qsTr("Retry"),
                busy: root.retrying ? qsTr("Trying again…") : "",
                panel: { title: qsTr("Couldn't list your stores"), about: Backend.providersError,
                         note: qsTr("If it keeps failing, restart the console.") },
                action: () => { root.retrying = true; Backend.retryProviders() },
            })
            const xbox = Backend.providers.find(x => x.id === "xodus")
            const xboxSignedIn = !!(xbox && xbox.account)
            for (const p of Backend.providers.filter(x => x.needsAccount)) {
                const facts = []
                const deferred = root.deferRuntimes && p.id !== "steam"
                if (p.client && p.account) {
                    facts.push({
                        label: p.id === "steam" ? qsTr("For games that check with Steam") : qsTr("To play its games"),
                        value: p.client.signedIn ? (p.client.settingUp ? qsTr("Setting up") : qsTr("Ready")) : deferred ? qsTr("Set up on first play") : qsTr("One more sign-in needed"),
                        tone: p.client.signedIn || deferred ? "" : "warn",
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
                        tone: linkKnown ? "" : p.xboxLink.error ? "bad" : "",
                    })
                }
                if (p.account) facts.push({ label: qsTr("Games"), value: p.refreshing ? qsTr("Updating…") : Format.number(p.games || 0) })
                rows.push({
                    text: p.name,
                    subtitle: !p.available ? p.reason : p.account ? qsTr("Signed in as %1").arg(p.account.name) : qsTr("Not signed in"),
                    detail: p.account ? qsTr("Sign out") : p.available ? qsTr("Sign in") : "",
                    enabled: p.available, busy: Busy.text("account:" + p.id),
                    panel: { title: p.name,
                             about: p.account ? ""
                                  : qsTr("Sign in to see and install the games you own here."),
                             facts: facts,
                             note: p.error || "" },
                    action: () => p.account
                        ? confirm.ask(qsTr("Sign out of %1?").arg(p.name), qsTr("Its games leave your library until you sign in again. Installed files stay."),
                                      qsTr("Sign out"), () => Busy.run("account:" + p.id, qsTr("Signing out of %1…").arg(p.name), "library.signOut", { provider: p.id }))
                        : root.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: root.shell, provider: p }),
                })
                if (p.account && p.xboxLink && xboxSignedIn && !p.xboxLink.linked && linkKnown) rows.push({
                    text: qsTr("Link Xbox to %1").arg(p.name),
                    subtitle: qsTr("To play its Game Pass games"),
                    detail: qsTr("Link"),
                    panel: { title: qsTr("Link Xbox to %1").arg(p.name),
                             about: p.xboxLink.instructions || qsTr("Some Game Pass games come from %1. Link your Xbox account on its website to play them here.").arg(p.name),
                             note: qsTr("The page closes by itself once Xbox is linked.") },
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
                            ? qsTr("Some games need it. You do this once.")
                            : qsTr("Needed to install and play its games. You do this once."),
                        detail: qsTr("Sign in"),
                        panel: { title: qsTr("Finish %1 sign-in").arg(p.name), about: p.client.why },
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
                        panel: { title: qsTr("Use Steam's own sign-in window"), about: p.client.why,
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
                    panel: { title: qsTr("Sign in to the %1 again").arg(p.client.name), about: p.client.why,
                             note: qsTr("Close the window without signing in to keep the sign-in you have.") },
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
                                  : installed ? qsTr("%1 installed").arg(Format.games(p.games || 0))
                                  : qsTr("Not set up yet"),
                        detail: p.available ? action : "",
                        enabled: p.available,
                        panel: { title: p.name,
                                 about: qsTr("Sign in and install games in its own window. They appear in your library when you close it.")
                                        + (xboxSignedIn ? " " + qsTr("For Game Pass games, sign in there with your Xbox account.") : ""),
                                 facts: [
                                     { label: qsTr("Account"), value: signedIn ? qsTr("Signed in") : qsTr("Not signed in") },
                                 ],
                                 note: qsTr("The left stick moves the pointer, A clicks and the right stick scrolls.") },
                        action: () => Busy.run("client:" + p.id, qsTr("Opening %1…").arg(p.name), "library.openLauncher", { provider: p.id }, null,
                                               { recheck: finish => root.shell.recheckRunning(finish) }),
                    })
                    if (xboxSignedIn && linkUrl && !signedIn) rows.push({
                        text: qsTr("Link Xbox to %1").arg(p.name),
                        subtitle: qsTr("To play its Game Pass games"),
                        detail: qsTr("Link"),
                        panel: { title: qsTr("Link Xbox to %1").arg(p.name),
                                 about: qsTr("Some Game Pass games come from %1. Link your Xbox account on its website to play them here.").arg(p.name) },
                        action: () => root.shell.openPartnerLinkPage(p.id, p.name, linkUrl, null),
                    })
                }
            }
            // Achievements for emulated games: an account, not a store.
            const ra = root.retro
            rows.push({
                text: "RetroAchievements",
                subtitle: ra.username ? qsTr("Signed in as %1").arg(ra.username) : qsTr("Not signed in"),
                detail: ra.username ? qsTr("Manage") : qsTr("Sign in"),
                panel: { title: "RetroAchievements", about: qsTr("Earn achievements in older console games, and see your progress on each game's page.") },
                action: () => root.shell.push(Qt.resolvedUrl("RetroAchievementsPage.qml"), { shell: root.shell }),
            })
            // Social: Discord friends & rich presence (#33)
            const disc = root.discordNet
            if (disc) {
                const ready = disc.state === "ready"
                rows.push({
                    text: "Discord",
                    subtitle: ready ? qsTr("Signed in") : qsTr("Not signed in"),
                    detail: ready ? qsTr("Manage") : qsTr("Sign in"),
                    panel: { title: "Discord", about: qsTr("See which friends are online, read messages, and share what you're playing.") },
                    action: () => root.shell.push(Qt.resolvedUrl("DiscordSignInPage.qml"), { shell: root.shell, network: disc }),
                })
            }
            const fluxer = root.fluxerNet
            if (fluxer) rows.push({
                text: qsTr("Fluxer"),
                subtitle: fluxer.signedIn ? (fluxer.account ? qsTr("Signed in as %1").arg(fluxer.account) : qsTr("Signed in")) : qsTr("Not signed in"),
                detail: fluxer.signedIn ? qsTr("Manage") : qsTr("Sign in"),
                panel: { title: "Fluxer", about: qsTr("A chat app, like Discord. See which friends are online, and read messages.") },
                action: () => root.shell.push(Qt.resolvedUrl("FluxerSignInPage.qml"), { shell: root.shell, network: fluxer }),
            })
            if (root.offerContinue) rows.push({ text: qsTr("Continue"), action: () => root.continued() })
            return rows
        }
    }
    property bool retrying: false   // the store list, asked for again by the player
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
        function onProvidersErrorChanged() { root.retrying = false }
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
