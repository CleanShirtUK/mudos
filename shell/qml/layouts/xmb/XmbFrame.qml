import QtQuick
import Mudos

// A page on the cross bar. Opened from it, it is what the chosen entry holds:
// its list in line with the cross, over the same silk, with the cross still
// there to the left (XmbBar.opened). With the screen to itself it has its name
// at the top left.
Item {
    id: frame
    property var page
    readonly property bool beside: Ui.laid(width)
    readonly property rect area: beside ? Qt.rect(25, 120, width - 25 - Theme.margin, height - 120 - 100)
                                        : Qt.rect(Theme.margin, 200, width - 2 * Theme.margin, height - 200 - 120)

    Backdrop { anchors.fill: parent }
    XmbWords {
        visible: !frame.beside
        lit: 1
        x: Theme.margin
        y: 100
        width: parent.width - 2 * x - 320
        text: frame.page ? frame.page.title : ""
        font.pixelSize: Theme.textLarge
    }
    HintBar {   // only what the cross and A and B do not already say
        pill: false
        ink: Theme.text
        opacity: 0.6
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.margin; bottomMargin: 44 }
        hints: frame.page ? frame.page.shownHints.filter(h => h.button !== "a" && h.button !== "b") : []
    }
}
