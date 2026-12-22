import QtQuick
import Mudos

// A settings page is a window on the desktop, titled with the page's name.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(win.x + 64, win.y + win.barHeight + 40,
                                         win.width - 128, win.height - win.barHeight - 40 - 120)
    // The window's inside, below its title bar: pages clip to it.
    readonly property rect bounds: Qt.rect(win.x, win.y + win.barHeight, win.width, win.height - win.barHeight)
    Backdrop { anchors.fill: parent }
    AquaMenuBar { width: parent.width; current: frame.page ? frame.page.title : "" }
    AquaWindow {
        id: win
        x: 80; y: 80
        width: parent.width - 160
        height: parent.height - 120
        title: frame.page ? frame.page.title : ""
        HintBar {
            anchors { right: parent.right; bottom: parent.bottom; margins: 32 }
            hints: frame.page ? frame.page.shownHints : []
        }
    }
}
