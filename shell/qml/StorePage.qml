import QtQuick
import Mudos

// Every store at once: Steam, Epic and GOG as one shop. Shelves of what is
// free, on sale, selling and new; Y searches every store together. A game
// that several stores sell is one card, with a dot per store; its page shows
// each store's price, and buying happens on the phone (a QR code).
SubPage {
    id: page
    title: "Store"
    property var sections: []
    property string query: ""
    property var results: null       // null: not searching
    property bool loading: false
    property string error: ""
    readonly property var shown: results !== null
        ? [{ id: "results", title: results.length ? "Results for “" + query + "”" : "Nothing found for “" + query + "”", items: results }]
        : sections
    readonly property var current: shelves.currentItem ? shelves.currentItem.focusItem : null

    hints: keyboard.visible ? [] : current
        ? [{ button: "a", text: "Buy options" }, { button: "y", text: "Search" }].concat(
              results !== null ? [{ button: "x", text: "Clear search" }] : []).concat([{ button: "b", text: "Back" }])
        : [{ button: "y", text: "Search" }, { button: "b", text: "Back" }]

    function load() {
        loading = true
        error = ""
        Backend.call("store.home", {}, (r, err) => {
            loading = false
            if (err) { error = err; return }
            sections = r.sections || []
        })
    }
    function search(text) {
        query = text.trim()
        if (!query) { results = null; return }
        loading = true
        Backend.call("store.search", { query: query }, (r, err) => {
            loading = false
            if (err) { page.shell.toast(err, "bad"); return }
            results = r.items || []
            shelves.currentIndex = 0
            shelves.forceActiveFocus()
        })
    }
    function openKeyboard() {
        typed = query
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    property string typed: ""
    Component.onCompleted: load()

    Keys.onPressed: (event) => {
        if (keyboard.visible) return
        if (event.key === Buttons.y) { openKeyboard(); event.accepted = true }
        else if (event.key === Buttons.x && results !== null) { results = null; query = ""; event.accepted = true }
        else if (Buttons.is(event, Buttons.b)) {
            if (results !== null) { results = null; query = "" } else page.shell.pop()
            event.accepted = true
        }
    }

    ListView {
        id: shelves
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        focus: true
        clip: true
        model: page.shown
        spacing: 30
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 400
        highlightMoveDuration: Theme.normal
        cacheBuffer: 1400

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            readonly property var focusItem: row.currentIndex >= 0 ? modelData.items[row.currentIndex] : null
            width: shelves.width
            height: 56 + 360
            focus: ListView.isCurrentItem

            Text {
                x: Theme.margin
                height: 48
                verticalAlignment: Text.AlignVCenter
                text: shelf.modelData.title
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
            }
            ListView {
                id: row
                y: 56
                width: parent.width
                height: 360
                orientation: ListView.Horizontal
                focus: true
                model: shelf.modelData.items
                spacing: 24
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin - 220
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: StoreCard {
                    required property var modelData
                    required property int index
                    y: 15
                    game: modelData
                    selected: shelf.activeFocus && ListView.isCurrentItem
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a) && shelf.focusItem) {
                        page.shell.push(Qt.resolvedUrl("StoreGamePage.qml"), { shell: page.shell, game: shelf.focusItem })
                        event.accepted = true
                    }
                }
            }
        }
    }

    Column {   // loading, failed, or nothing at all
        anchors.centerIn: parent
        spacing: 24
        visible: page.shown.length === 0 || (page.loading && page.results === null && page.sections.length === 0)
        BusyDots { anchors.horizontalCenter: parent.horizontalCenter; visible: page.loading }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.loading ? "Visiting the stores…" : page.error ? "The stores could not be reached." : "Nothing in the stores right now."
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
    BusyDots {   // a search on its way, over what is shown
        anchors { right: parent.right; top: parent.top }
        visible: page.loading && page.shown.length > 0
    }

    Rectangle {   // what is being typed
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
        width: Math.min(parent.width, 1100)
        height: 84
        radius: Theme.pill(84)
        color: Theme.background
        border.color: Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: page.typed ? page.typed + "▏" : "Search Steam, Epic and GOG"
            color: page.typed ? Theme.text : Theme.textDim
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
        function close() { visible = false; shelves.forceActiveFocus() }
        onTyped: (text) => page.typed = page.typed + text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onEnter: { close(); page.search(page.typed) }
        onClosed: close()
    }
}
