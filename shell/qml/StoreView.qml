import QtQuick
import QtQuick.Effects
import Mudos

// Every store at once: Steam, Epic and GOG as one shop, with PC ports and
// recompilations first (Quiver's catalogue: those whose game is at hand, then
// those still waiting for it). Shelves of what is free, on sale, selling and new; Y searches every store together and the
// results fill a grid that fits whatever room the view has. A game that
// several stores sell is one card, with a dot per store; its page shows each
// store's price, and buying happens on the phone (a QR code).
// Used by the Store space (StoreTab) and the Store page (StorePage).
FocusScope {
    id: view
    property var shell
    property real sideMargin: Theme.margin    // between the edge and the first card
    property real bottomFade: 110             // soft bottom fade height (px)
    property var sections: []
    property string query: ""
    property var results: null       // null: not searching
    property bool loading: false
    property bool loaded: false
    property string error: ""
    property var unavailable: []
    property string homeRequest: ""
    property bool homeLoading: false
    property string typed: ""
    readonly property bool searching: results !== null
    readonly property bool typing: keyboard.visible
    readonly property var current: searching
        ? (grid.currentIndex >= 0 && results.length ? results[grid.currentIndex] : null)
        : (shelves.currentItem ? shelves.currentItem.focusItem : null)
    readonly property var hints: typing ? [] : (current ? [{ button: "a", text: current.port ? "Open" : "Buy options" }] : [])
        .concat([{ button: "y", text: "Search" }])
        .concat(searching ? [{ button: "b", text: "Clear search" }] : [])
        .concat(!searching && (unavailable.length || error) && !homeLoading ? [{ button: "x", text: qsTr("Retry") }] : [])

    function applyHome(r) {
        const selected = shelves.currentItem
        const id = selected ? selected.modelData.id : ""
        const card = selected ? selected.cardIndex : 0
        sections = r.sections || []
        unavailable = r.unavailable || []
        const index = sections.findIndex(s => s.id === id)
        if (index >= 0) {
            shelves.currentIndex = index
            if (shelves.currentItem) shelves.currentItem.cardIndex = Math.min(card, sections[index].items.length - 1)
        }
    }
    function load() {
        if (homeLoading) return
        homeLoading = true
        error = ""
        homeRequest = String(Date.now()) + String(Math.random())
        const request = homeRequest
        Backend.call("store.home", { requestId: request }, (r, err) => {
            if (view.homeRequest !== request) return
            view.homeLoading = false
            view.loaded = true
            if (err) { view.error = err; return }
            view.applyHome(r)
        })
    }
    function search(text) {
        query = text.trim()
        if (!query) { clearSearch(); return }
        loading = true
        Backend.call("store.search", { query: query }, (r, err) => {
            view.loading = false
            if (err) { view.shell.toast(err, "bad"); return }
            view.results = r.items || []
            grid.currentIndex = 0
            grid.positionViewAtBeginning()
            grid.forceActiveFocus()
        })
    }
    function clearSearch() {
        results = null
        query = ""
        shelves.forceActiveFocus()
    }
    function openKeyboard() {
        typed = query
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    function open(game) {
        if (!game) return
        view.shell.push(Qt.resolvedUrl(game.port ? "PortPage.qml" : "StoreGamePage.qml"), { shell: view.shell, game: game })
    }
    // Which ports' games are at hand changed: their shelves again.
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "store.homeProgress" && params.requestId === view.homeRequest && view.homeLoading)
                view.applyHome(params)
            if (view.loaded && !view.homeLoading && (method === "romm.indexChanged" || method === "ports.changed"
                                                 || method === "companion.fulfilled")) view.load()
        }
    }
    // The shops are visited the first time the view is shown, not at start-up.
    onVisibleChanged: if (visible && !loaded && !homeLoading) load()
    Component.onCompleted: if (visible) load()

    Keys.onPressed: (event) => {
        if (keyboard.visible) return
        if (event.key === Buttons.y) { openKeyboard(); event.accepted = true }
        else if (!searching && event.key === Buttons.x && (unavailable.length || error)) { load(); event.accepted = true }
        else if (searching && (event.key === Buttons.x || Buttons.is(event, Buttons.b))) { clearSearch(); event.accepted = true }
    }

    // ---- shelves ---------------------------------------------------------------
    ListView {
        id: shelves
        anchors.fill: parent
        visible: !view.searching
        focus: !view.searching
        // Never clipped (docs/themes/README.md, "Never clip"): each shelf's
        // title and row show while all of them is in view, above the hints,
        // and fade out whole when not (Ui.fits).
        function shows(shelf, item, inset) {
            return Ui.fits(shelf.y + item.y + inset, item.height - 2 * inset, contentY, height - 104)
        }
        model: view.sections
        spacing: 24
        topMargin: 8
        bottomMargin: view.bottomFade + 20
        keyNavigationEnabled: true
        highlightRangeMode: ListView.NoHighlightRange
        // whole shelves at a time (Ui.wholeScroll), never one cut by the top
        function reveal() { const y = Ui.wholeScroll(shelves, height - 104); if (Math.abs(y - contentY) > 0.5) { glide.to = y; glide.restart() } }
        onCurrentIndexChanged: Qt.callLater(reveal)
        onHeightChanged: Qt.callLater(reveal)
        NumberAnimation { id: glide; target: shelves; property: "contentY"; duration: Theme.normal; easing.type: Easing.OutCubic }
        // What this space is, next to Library (installed) and Available (one press).
        header: Item {   // its height from the text's: on the Text itself that looped
            width: shelves.width
            height: visible ? note.implicitHeight + 20 : 0
            visible: view.sections.length > 0 && (view.unavailable.length > 0 || !!view.error)
            Text {
                id: note
                x: view.sideMargin
                width: parent.width - 2 * view.sideMargin
                text: view.error || qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
                wrapMode: Text.WordWrap   // wrapped, never shrunk or cut (OBS-12)
                maximumLineCount: 2
                elide: Text.ElideRight
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }
        highlightMoveDuration: Theme.normal
        cacheBuffer: 1400

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            property alias cardIndex: row.currentIndex
            readonly property var focusItem: row.currentIndex >= 0 ? modelData.items[row.currentIndex] : null
            readonly property bool hasSub: !!(modelData && modelData.subtitle)
            width: shelves.width
            height: shelfHeader.height + 4 + row.height
            focus: ListView.isCurrentItem

            ShelfHeader {   // its subtitle wrapped under the title, never cut (OBS-12)
                id: shelfHeader
                opacity: shelves.shows(shelf, shelfHeader, 0) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                x: view.sideMargin
                width: parent.width - 2 * view.sideMargin
                title: shelf.modelData.title || ""
                subtitle: shelf.hasSub ? shelf.modelData.subtitle : ""
            }
            ListView {
                id: row
                opacity: shelves.shows(shelf, row, 6) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                y: shelfHeader.height + 4
                width: parent.width
                height: Ui.shelfRowHeight
                orientation: ListView.Horizontal
                focus: true
                clip: true
                // the ends fade where the screen cuts a card; in a panel none is cut
                layer.enabled: Theme.bareWallpaper && (!atXBeginning || !atXEnd)
                layer.effect: MultiEffect { maskEnabled: true; maskSource: rowFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
                model: shelf.modelData.items
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                // room for the chosen card to grow without being cut
                leftMargin: Math.max(view.sideMargin, 24)
                rightMargin: Math.max(view.sideMargin, 24)
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: leftMargin
                preferredHighlightEnd: width - rightMargin - Ui.shelfCardWidth
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: Item {
                    id: slot
                    opacity: Ui.across(x, width, row, Theme.bareWallpaper) ? 1 : 0   // never cut but at the screen's edge
                    Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                    required property var modelData
                    required property int index
                    readonly property bool isSel: shelf.activeFocus && ListView.isCurrentItem
                    width: Ui.shelfCardWidth
                    height: row.height
                    z: isSel ? 2 : 1
                    StoreCard {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        game: slot.modelData
                        selected: slot.isSel
                        onActivated: {
                            shelves.currentIndex = shelf.index
                            row.currentIndex = slot.index
                            view.open(slot.modelData)
                        }
                    }
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a)) { view.open(shelf.focusItem); event.accepted = true }
                }
            }
            EdgeFade {
                id: rowFade
                target: row
                fadeHeight: 0
                leftFadeWidth: row.atXBeginning ? 0 : 96
                rightFadeWidth: row.atXEnd ? 0 : 96
            }
        }
    }

    // ---- search results: a grid that fits the view -----------------------------
    GridView {
        id: grid
        anchors { fill: parent; leftMargin: Math.max(0, view.sideMargin - 16); rightMargin: Math.max(0, view.sideMargin - 16) }
        visible: view.searching
        focus: view.searching
        topMargin: 12
        bottomMargin: view.bottomFade + 20
        model: view.results || []
        readonly property int columns: Math.max(1, Math.floor(width / (Theme.surfaceStyle.material === "liquid" ? 292 : 270)))
        cellWidth: Math.floor(width / columns)
        cellHeight: Theme.surfaceStyle.material === "liquid" ? 426 : 408
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 56
        preferredHighlightEnd: Math.max(56 + cellHeight, height - 20)
        highlightMoveDuration: Theme.normal
        cacheBuffer: 1200
        header: Item {
            width: grid.width
            height: 56
            Halo { target: resultsFor }   // a label: a soft glow behind it
            Text {
            id: resultsFor
            width: grid.width
            height: 56
            leftPadding: 16

            verticalAlignment: Text.AlignVCenter
            text: view.results && view.results.length ? "Results for “" + view.query + "”" : "Nothing found for “" + view.query + "”"
            color: Theme.text
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
        }
        }
        delegate: Item {
            required property var modelData
            required property int index
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height - view.bottomFade) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            StoreCard {
                anchors.centerIn: parent
                game: parent.modelData
                selected: grid.activeFocus && parent.index === grid.currentIndex
            }
        }
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a)) { view.open(view.current); event.accepted = true }
        }
    }

    Notice {   // loading, failed, or nothing at all
        anchors.centerIn: parent
        visible: !view.searching && view.sections.length === 0
        busy: view.homeLoading
        text: view.homeLoading ? qsTr("Loading stores…") : view.error ? qsTr("Could not load the Store. Press X to retry.")
                : view.unavailable.length ? qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
                : qsTr("Find new games or native versions here. No offers available right now.")
    }
    BusyDots {   // a search on its way, over what is shown
        anchors { right: parent.right; rightMargin: view.sideMargin; top: parent.top }
        visible: view.searching ? view.loading : view.homeLoading && view.sections.length > 0
    }

    Rectangle {   // what is being typed
        visible: keyboard.visible
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 - keyboard.height * (1 - keyboard.scale) }
        width: Math.min(parent.width - 2 * view.sideMargin, 1100)
        height: 84
        radius: Theme.pill(84)
        color: Theme.background
        border.color: Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: view.typed ? view.typed + "▏" : "Search Steam, Epic, GOG and native versions"
            color: view.typed ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
        // never wider than the room it is in
        scale: Math.min(1, view.width / width)
        transformOrigin: Item.Bottom
        function close() { visible = false; (view.searching ? grid : shelves).forceActiveFocus() }
        onTyped: (text) => view.typed = view.typed + text
        onBackspace: view.typed = view.typed.slice(0, -1)
        onEnter: { close(); view.search(view.typed) }
        onClosed: close()
    }
}
