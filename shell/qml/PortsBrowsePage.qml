import QtQuick
import Mudos

// Every native version ready for a game at hand (ports.ready), as a grid:
// the Available shelf's View All. A opens one, as on the shelf.
SubPage {
    id: page
    title: qsTr("Native versions")
    subtitle: page.ports.length > 0
              ? (page.ports.length === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(page.ports.length)))
              : page.loading ? qsTr("Loading…")
              : page.error !== "" ? qsTr("Unavailable")
              : qsTr("0 games")
    hints: [].concat(
        page.ports.length > 0 ? [{ button: "a", text: qsTr("Open") }] : [],
        page.error !== "" && !page.loading ? [{ button: "x", text: qsTr("Retry") }] : [],
        [{ button: "b", text: qsTr("Back") }]
    )
    property var ports: []
    property bool loading: false
    waitCards: true   // while it loads: empty cards (SubPage)
    property string error: ""
    function load() {
        if (loading) return
        loading = true
        error = ""
        Backend.call("ports.ready", {}, (r, err) => {
            page.loading = false
            if (err) {
                page.error = String(err)
                return
            }
            const next = r || []
            if (JSON.stringify(next) !== JSON.stringify(page.ports))
                page.ports = next
        })
    }
    Component.onCompleted: load()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "ports.changed" || method === "romm.indexChanged") page.load()
        }
    }

    Backing { quiet: true; target: portsEmpty; padding: 32 }
    Column {
        id: portsEmpty
        visible: page.ports.length === 0
        anchors.centerIn: parent
        width: Math.min(parent.width - 2 * Theme.margin, 760)
        spacing: 8
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: page.loading ? qsTr("Checking native versions of your games…")
                : page.error !== "" ? qsTr("Couldn’t load native versions")
                : qsTr("No native versions ready right now")
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: page.loading ? qsTr("This can take a moment while Mudos finds your games.")
                : page.error !== "" ? qsTr("%1. Press X to retry.").arg(page.error)
                : qsTr("Native versions appear here automatically once their games are in your library.")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }

    GridView {
        id: grid
        focus: true
        visible: page.ports.length > 0
        readonly property var fit: Ui.gridFit(parent.width, parent.height, Theme.cardGap)
        x: -fit.gapX / 2
        width: fit.width
        height: fit.height
        cellWidth: fit.cellWidth
        cellHeight: fit.cellHeight
        snapMode: GridView.SnapToRow
        model: page.ports
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: Math.max(0, height - cellHeight)
        highlightMoveDuration: Theme.fast
        cacheBuffer: 1200
        CardLens { id: portLens; view: grid }
        delegate: Item {
            readonly property Item lensTarget: portCard
            required property var modelData
            required property int index
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            z: GridView.isCurrentItem ? 2 : 1
            StoreCard {
                id: portCard
                lensed: portLens.wanted
                anchors.centerIn: parent
                width: grid.fit.cardWidth
                height: grid.fit.cardHeight
                game: modelData
                selected: parent.GridView.isCurrentItem && grid.activeFocus
                onActivated: {
                    grid.currentIndex = index
                    page.open(modelData)
                }
            }
        }
        Keys.onPressed: (event) => {
            Sounds.step(grid, event)
            if (Buttons.is(event, Buttons.a) && grid.currentIndex >= 0 && page.ports[grid.currentIndex]) {
                page.open(page.ports[grid.currentIndex])
                event.accepted = true
            }
        }
    }
    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (event.key === Buttons.x && !page.loading) {
            page.load()
            event.accepted = true
        }
    }
    function open(card) { page.shell.push(Qt.resolvedUrl("PortPage.qml"), { shell: page.shell, game: card }) }
}
