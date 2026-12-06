import QtQuick
import Mudos

SubPage {
    id: page
    title: "Accounts"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    AccountsMenu {
        anchors { left: parent.left; top: parent.top }
        width: Theme.listWidth
        height: parent.height
        shell: page.shell
        dialogParent: page
        focus: true
    }
}
