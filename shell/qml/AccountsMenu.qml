import QtQuick
import Mudos

// Every store's sign-in, and the Steam client's second one with its reason.
// Used by System › Accounts and by first-run setup.
FocusScope {
    id: root
    property var shell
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
                                 { label: "Games", value: p.account ? String(p.games || 0) : "–" },
                                 { label: "Library", value: p.refreshing ? "Updating…" : p.error ? "Could not update" : p.account ? "Up to date" : "–",
                                   tone: p.error ? "bad" : "" },
                             ],
                             note: p.error ? p.error : "" },
                    action: () => p.account
                        ? confirm.ask("Sign out of " + p.name + "?", "Its games leave your library until you sign in again. Installed files stay.",
                                      "Sign out", () => Backend.call("library.signOut", { provider: p.id }))
                        : root.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: root.shell, provider: p }),
                })
                // A provider's own client some games need (Steam's): its one extra sign-in.
                if (p.client) rows.push({
                    text: p.client.name,
                    subtitle: p.client.signedIn ? "Signed in. Games that need it start it by themselves."
                                                : "Some games only start with it. Sign in once.",
                    detail: p.client.signedIn ? "Sign in again" : "Sign in",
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
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
