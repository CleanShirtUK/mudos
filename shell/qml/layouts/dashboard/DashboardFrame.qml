import QtQuick
import Mudos

// A settings page on the dashboard: conduits behind, the page's name in the
// silver header, hints at the foot.
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin, 210, width - 2 * Theme.margin, height - 210 - 150)

    Backdrop { anchors.fill: parent }
    Rectangle { anchors.fill: parent; color: Qt.rgba(0.01, 0.02, 0.04, 0.62) }
    DashboardHeader { title: frame.page ? frame.page.title : "" }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: frame.page ? frame.page.shownHints : []
    }
}
