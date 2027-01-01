import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Accounts")
    category: "accounts"
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: accounts.currentPanel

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
