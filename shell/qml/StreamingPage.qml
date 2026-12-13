import QtQuick
import QtCore
import Mudos

SubPage {
    id: page
    title: "Streaming"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    aside: streaming.currentPanel
    asideMinHeight: streaming.listHeight

    // The first visit explains it (it used to be a setup step).
    Settings { id: tips; category: "tips"; property bool streaming: false }
    Component.onCompleted: if (!tips.streaming) {
        tips.streaming = true
        page.shell.toast("Play this console on a phone, tablet, TV or computer with the free Moonlight app: "
                         + "turn streaming on, then pair each device once with the PIN it shows.", "info")
    }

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
