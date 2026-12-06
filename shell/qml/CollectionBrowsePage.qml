import QtQuick
import Mudos

// Everything one Collection shelf offers, as a searchable, sortable grid.
SubPage {
    id: page
    property string provider: ""
    property string platform: ""
    property string kind: ""
    hints: []

    GameBrowser {
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        focus: true
        shell: page.shell
        provider: page.provider
        platform: page.platform
        kind: page.kind
        collectionMode: true
        settingsKey: "store"
        topInset: 0
    }
}
