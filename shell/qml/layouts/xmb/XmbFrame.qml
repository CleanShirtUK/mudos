import QtQuick
import QtQuick.Effects
import Mudos

// A settings page over the month's colour: its name light and glowing at the
// top left, date and time at the top right, hints at the foot.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin + 40, 250, width - 2 * Theme.margin - 40, height - 250 - 170)

    Backdrop { anchors.fill: parent }
    Text {
        id: heading
        x: Theme.margin + 40
        y: 120
        text: frame.page ? frame.page.title : ""
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textTitle
        font.weight: Font.Light
        layer.enabled: true
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "white"; shadowBlur: 0.6
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; shadowOpacity: 0.45 }
    }
    Rectangle {   // a thread of light under the name
        x: heading.x; y: heading.y + heading.height + 18
        width: frame.width - 2 * heading.x; height: 1
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.6) }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
        }
    }
    XmbClock { anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 64 } }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: frame.page ? frame.page.shownHints : []
    }
}
