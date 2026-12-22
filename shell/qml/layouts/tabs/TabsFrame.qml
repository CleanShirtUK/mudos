import QtQuick
import Mudos

// Chrome around a settings page: backdrop, title top left, status top right,
// button hints bottom right. `area` is where the page's content goes.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin, heading.y + heading.height + 48,
                                         width - 2 * Theme.margin,
                                         hintBar.y - 24 - (heading.y + heading.height + 48))

    Backdrop { anchors.fill: parent }
    Text {
        id: heading
        x: Theme.margin
        y: 96
        text: frame.page ? frame.page.title : ""
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.DemiBold
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; verticalCenter: heading.verticalCenter } }
    HintBar {
        id: hintBar
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: frame.page ? frame.page.shownHints : []
    }
}
