import QtQuick
import Mudos

// A settings page floats over the living backdrop: its name in a capsule of
// glass at the top, the hints in another at the foot.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin, 200, width - 2 * Theme.margin, height - 200 - 160)
    Backdrop { anchors.fill: parent }
    LiquidGlass {
        x: Theme.margin - 30; y: 50
        width: title.implicitWidth + 80; height: 100
        frost: 6
    }
    Text {
        id: title
        x: Theme.margin + 10; y: 50
        height: 100
        verticalAlignment: Text.AlignVCenter
        text: frame.page ? frame.page.title : ""
        color: "white"
        font.family: Theme.displayFont
        font.pixelSize: Theme.textTitle
        font.weight: Font.Bold
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 82 } }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: frame.page ? frame.page.hints : []
    }
}
