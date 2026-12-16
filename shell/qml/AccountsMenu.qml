import QtQuick
import Mudos

// Every store's sign-in: one row each. Steam's own client (some games need
// it) shows up only when it needs signing in again.
// Used by System › Accounts and by first-run setup.
FocusScope {
    id: root
    property var shell
    property bool showLaunchers: false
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
            for (const p of Backend.providers.filter(x => x.needsAccount)) {
                rows.push({
                    text: p.name,
                    subtitle: !p.available ? p.reason : p.account ? "Signed in as " + p.account.name : "Not signed in",
                    detail: p.account ? "Sign out" : p.available ? "Sign in" : "",
                    enabled: p.available,
                    panel: { title: p.name,
                             about: !p.available ? p.reason
                                  : p.account ? "Its games are in your library; install them from Available."
                                  : "Sign in once to see and install the games you own here.",
                             facts: [
                                 { label: "Account", value: p.account ? p.account.name : "Not signed in", tone: p.account ? "" : "warn" },
                             ].concat(p.client && p.account ? [{ label: "For games that need it", value: p.client.signedIn ? "Ready" : "Needs signing in",
                                                                 tone: p.client.signedIn ? "good" : "warn" }] : []).concat([
                                 { label: "Games", value: p.account ? String(p.games || 0) : "–" },
                                 { label: "Library", value: p.refreshing ? "Updating…" : p.error ? "Could not update" : p.account ? "Up to date" : "–",
                                   tone: p.error ? "bad" : "" },
                             ]),
                             note: p.error ? p.error : "" },
                    action: () => p.account
                        ? confirm.ask("Sign out of " + p.name + "?", "Its games leave your library until you sign in again. Installed files stay.",
                                      "Sign out", () => Backend.call("library.signOut", { provider: p.id }))
                        : root.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: root.shell, provider: p }),
                })
                // A provider's own client some games need (Steam's): one more
                // sign-in, offered only when it is missing (signed in, it is
                // just a fact on the row above).
                if (p.client && p.account && !p.client.signedIn) rows.push({
                    text: "Finish " + p.name + " sign-in",
                    subtitle: "A few games need it. One more sign-in, once.",
                    detail: "Sign in",
                    panel: { title: p.client.name, about: p.client.why,
                             facts: [{ label: "Status", value: p.client.signedIn ? "Signed in" : "Not signed in",
                                       tone: p.client.signedIn ? "good" : "warn" }],
                             note: "It stays out of sight: the console starts it when the console starts." },
                    action: () => confirm.ask("Sign in to the " + p.client.name + "?",
                        p.client.why + " Its sign-in window opens next: the stick moves the pointer and A clicks. "
                        + "Scanning its QR code with the Steam app is quickest. It closes by itself when you are done.",
                        "Continue", () => Backend.call("library.clientSignIn", { provider: p.id }, (r, err) => {
                            if (err) root.shell.toast(err, "bad")
                        }), false),
                })
            }
            if (root.showLaunchers) {
                for (const p of Backend.providers.filter(x => x.managedLauncher)) {
                    const installed = p.managedLauncher.installed
                    const action = installed ? qsTr("Open") : qsTr("Install")
                    rows.push({
                        text: p.name,
                        subtitle: !p.available ? p.reason
                                  : installed ? qsTr("%n installed game(s)", "", p.games || 0) : qsTr("Setup required"),
                        detail: p.available ? action : "",
                        enabled: p.available,
                        panel: { title: p.name,
                                 about: qsTr("Sign in and manage downloads in its window. Installed games appear in your library when you close it."),
                                 note: qsTr("The left stick moves the pointer and A clicks.") },
                        action: () => Backend.call("library.openLauncher", { provider: p.id }, (r, err) => {
                            if (err) root.shell.toast(err, "bad")
                        }),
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
                panel: { title: "RetroAchievements",
                         about: "Games played in the console's emulators earn achievements, and each game's page shows your progress.",
                         facts: [{ label: "Account", value: ra.username || "Not signed in", tone: ra.username ? "" : "warn" }] },
                action: () => root.shell.push(Qt.resolvedUrl("RetroAchievementsPage.qml"), { shell: root.shell }),
            })
            // Social: Discord friends & rich presence (#33)
            const disc = root.discordNet
            if (disc) {
                const ready = disc.state === "ready"
                rows.push({
                    text: "Discord",
                    subtitle: ready ? "Signed in · Friends & presence active"
                              : "Friends & activity on Discord",
                    detail: ready ? "Connected" : "Sign in",
                    panel: { title: "Discord",
                             about: "See your Discord friends online, read messages, and share what you're playing.",
                             facts: [{ label: "Status", value: ready ? "Connected" : "Not signed in", tone: ready ? "good" : "warn" }] },
                    action: () => root.shell.push(Qt.resolvedUrl("DiscordSignInPage.qml"), { shell: root.shell, network: disc }),
                })
            }
            return rows
        }
    }
    property var retro: ({})
    property var discordNet: null
    function loadRetro() { Backend.call("achievements.retroStatus", {}, (r, err) => { if (!err) root.retro = r }) }
    // Discord's entry in a social overview, or null: no entry means this build
    // has no Discord helper, so Discord is not offered. (networks arrives from
    // C++ as a list that is not a JS Array: Array.isArray() is false for it.)
    function discordOf(overview) {
        const nets = overview && overview.networks ? Array.prototype.slice.call(overview.networks) : []
        return nets.find(n => n.id === "discord") || null
    }
    function loadSocial() {
        Backend.call("social.overview", {}, (r, err) => { if (!err) root.discordNet = root.discordOf(r) })
    }
    Component.onCompleted: { loadRetro(); loadSocial() }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "achievements.retroChanged") root.retro = params
            else if (method === "social.changed") root.discordNet = root.discordOf(params)
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
