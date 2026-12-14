import QtQuick
import Mudos

// Every native version ready for a game at hand (ports.ready), as a grid:
// the Available shelf's View All. A opens one, as on the shelf.
SubPage {
    id: page
    title: "Native versions"
    subtitle: page.ports.length + (page.ports.length === 1 ? " game" : " games")
    hints: [{ button: "a", text: "Open" }, { button: "b", text: "Back" }]
    property var ports: []
    function load() { Backend.call("ports.ready", {}, (r, err) => { if (!err) page.ports = r || [] }) }
    Component.onCompleted: load()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "ports.changed" || method === "romm.indexChanged") page.load()
        }
    }

    GridView {
        id: grid
        focus: true
        anchors { fill: parent; topMargin: 16 }
        cellWidth: 264
        cellHeight: 384
        model: page.ports
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 20
        preferredHighlightEnd: height - 60
        highlightMoveDuration: Theme.fast
        cacheBuffer: 1200
        delegate: Item {
            required property var modelData
            required property int index
            width: grid.cellWidth
            height: grid.cellHeight
            z: GridView.isCurrentItem ? 2 : 1
            StoreCard {
                anchors.centerIn: parent
                game: modelData
                selected: parent.GridView.isCurrentItem && grid.activeFocus
                onActivated: {
                    grid.currentIndex = index
                    page.open(modelData)
                }
            }
        }
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a) && grid.currentIndex >= 0 && page.ports[grid.currentIndex]) {
                page.open(page.ports[grid.currentIndex])
                event.accepted = true
            }
        }
    }
    function open(card) { page.shell.push(Qt.resolvedUrl("PortPage.qml"), { shell: page.shell, game: card }) }
}
