import QtQuick
import Mudos

// Chrome around a hard-edged page: the main bar, the page's categories on the
// left and its title over the right pane (PaneView). The hints are the page's own.
// `area` is where the page's content goes: rows start at 480 and their words
// at 504. A page with no pane has the whole screen under the bar.
Item {
    id: frame
    property var page
    property alias bar: topBar
    readonly property var pane: page ? page.pane : null
    readonly property rect area: pane || Theme.bladed ? view.area : Qt.rect(Theme.margin - 24, 140, width - 2 * Theme.margin + 48, 956 - 140)

    Backdrop { anchors.fill: parent }
    PaneView {
        id: view
        anchors.fill: parent
        visible: !!frame.pane || Theme.bladed && !(frame.page && frame.page.busyScreen)
        still: true
        focus: false
        title: frame.pane ? frame.pane.title : ""
        rows: frame.pane ? frame.pane.rows : []
        at: frame.pane ? frame.pane.at : ""
        heading: frame.page ? frame.page.title : ""
        detail: frame.page ? frame.page.detail : ""
        hintsOn: false
        onTapped: key => { if (frame.pane.pick) frame.pane.pick(key); else if (frame.page.zone === "settings") frame.page.shell.openSettings(key); else frame.page.shell.pop() }
    }
    TopBar {
        id: topBar
        width: parent.width
        area: frame.page ? frame.page.zone : ""
        busyTitle: frame.page && frame.page.busyScreen ? frame.page.title : ""
        onLeaving: frame.page.leaveBar()
        onOpened: where => frame.page.shell.openArea(where)
        onPower: frame.page.shell.openPowerMenu()
        onDownloads: frame.page.shell.openDownloads()
    }
}
