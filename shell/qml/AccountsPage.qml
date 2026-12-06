import QtQuick
import Mudos

SubPage {
    id: page
    title: "Accounts"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: 1000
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
                        : page.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: page.shell, provider: p }),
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
                            if (err) page.shell.toast(err, "bad")
                        })),
                })
            }
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
