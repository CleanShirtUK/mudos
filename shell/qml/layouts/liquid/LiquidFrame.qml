import QtQuick
import Mudos

// A sub-page floating cleanly over Main.qml's single live Backdrop (never
// spawning a second out-of-phase Backdrop), with a glass title pill at top and
// generous content area all the way down to the bottom margin.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin, 184, width - 2 * Theme.margin, height - 184 - 96)

    // Subtle dark veil so lists & grids stay legible over the warm glowing backdrop
    Rectangle {
        anchors.fill: parent
        color: Qt.rgba(0.03, 0.02, 0.04, 0.42)
    }

    LiquidGlass {
        x: Theme.margin - 24; y: 46
        width: Math.min(title.implicitWidth + 76, frame.width - 540); height: 92
        frost: 6
    }
    Text {
        id: title
        x: Theme.margin + 12; y: 46
        height: 92
        width: Math.min(implicitWidth, frame.width - 616)
        verticalAlignment: Text.AlignVCenter
        text: frame.page ? frame.page.title : ""
        color: "white"
        fontSizeMode: Text.Fit
        minimumPixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
        maximumLineCount: 2
        elide: Text.ElideRight
        font.family: Theme.displayFont
        font.pixelSize: Theme.textTitle
        font.weight: Font.Bold
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 78 } }
    HintBar {
        visible: frame.page && frame.page.shownHints && frame.page.shownHints.length > 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: frame.page ? frame.page.shownHints : []
    }
}
