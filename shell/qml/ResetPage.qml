import QtQuick
import Mudos

// System › Reset (F23): ResetRows, each with what it does beside it.
SubPage {
    id: page
    title: qsTr("Reset")
    category: "about"
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    Component.onCompleted: list.forceActiveFocus()
    ResetRows { id: resets; shell: page.shell; host: page; returnFocus: list }
    aside: (resets.items[list.currentIndex] || resets.items[0]).panel

    MenuList {
        id: list
        width: page.listWidth
        focus: true
        items: resets.items
    }
}
