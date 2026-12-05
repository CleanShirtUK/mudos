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
        items: Backend.providers.filter(p => p.needsAccount).map(p => ({
            text: p.name,
            subtitle: !p.available ? p.reason : p.account ? "Signed in as " + p.account.name : "Not signed in",
            detail: p.account ? "Sign out" : p.available ? "Sign in" : "",
            enabled: p.available,
            action: () => p.account
                ? confirm.ask("Sign out of " + p.name + "?", "Its games leave your library until you sign in again. Installed files stay.",
                              "Sign out", () => Backend.call("library.signOut", { provider: p.id }))
                : page.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: page.shell, provider: p }),
        }))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
