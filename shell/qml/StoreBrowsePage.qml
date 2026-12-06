import QtQuick
import Mudos

// Everything one Store shelf offers, as a searchable, sortable grid.
SubPage {
    id: page
    property string provider: ""
    property string platform: ""
    hints: []

    GameBrowser {
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        focus: true
        shell: page.shell
        provider: page.provider
        platform: page.platform
        storeMode: true
        settingsKey: "store"
        topInset: 0
    }
}
