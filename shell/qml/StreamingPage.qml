import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Streaming")
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: streaming.currentPanel
    asideMinHeight: streaming.listHeight
    loading: !streaming.loaded   // P8
    onRetry: () => { streaming.loadError = ""; streaming.refresh() }
    Connections {
        target: streaming
        function onLoadErrorChanged() { page.loadError = streaming.loadError }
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
