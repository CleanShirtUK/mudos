import QtQuick
import Mudos

SubPage {
    id: page
    title: "Streaming"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    aside: streaming.currentPanel
    asideMinHeight: streaming.listHeight

    StreamingMenu {
        id: streaming
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        height: parent.height
        shell: page.shell
        dialogParent: page
        focus: true
    }
}
