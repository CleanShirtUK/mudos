import QtQuick
import Mudos

SubPage {
    id: page
    title: "Accounts"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    aside: accounts.currentPanel
    asideMinHeight: accounts.listHeight

    AccountsMenu {
        id: accounts
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        height: parent.height
        shell: page.shell
        showLaunchers: true
        dialogParent: page
        focus: true
    }
}
