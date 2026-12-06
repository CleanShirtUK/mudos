import QtQuick
import Mudos

// Every store's sign-in, and the Steam client's second one with its reason.
// Used by System › Accounts and by first-run setup.
FocusScope {
    id: root
    property var shell
    property Item dialogParent: parent   // full-screen item the confirm dialog covers
    property alias currentIndex: menu.currentIndex
    implicitHeight: menu.implicitHeight

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: parent.width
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
                    action: () => confirm.ask("Sign in to the " + p.client.name + "?",
                        p.client.why + " Its sign-in window opens next: the stick moves the pointer and A clicks. "
                        + "Scanning its QR code with the Steam app is quickest. It closes by itself when you are done.",
                        "Continue", () => Backend.call("library.clientSignIn", { provider: p.id }, (r, err) => {
                            if (err) root.shell.toast(err, "bad")
                        })),
                })
            }
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
