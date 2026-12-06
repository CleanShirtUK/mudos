import QtQuick
import Mudos

// One shelf's games in full, as a searchable, sortable grid: an Available
// shelf (a store, a system, a kind of port) or a row of a grouped view.
SubPage {
    id: page
    property string provider: ""
    property string platform: ""
    property string kind: ""
    property string groupBy: ""
    property string groupKey: ""
    property bool availableMode: true   // games to install; false: installed ones
    property string settingsKey: ""
    property string view: "grid"         // the first time: grid | groups
    hints: []

    GameBrowser {
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        // Down to the screen's edge: the frame keeps room for hints this page draws itself.
        anchors.bottomMargin: -80
        focus: true
        shell: page.shell
        provider: page.provider
        platform: page.platform
        kind: page.kind
        fixedGroupBy: page.groupBy
        fixedGroupKey: page.groupKey
        availableMode: page.availableMode
        settingsKey: page.settingsKey || (page.availableMode ? "store" : "library-group")
        view: page.view
        topInset: 0
    }
}
