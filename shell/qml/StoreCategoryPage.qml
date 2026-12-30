import QtQuick
import Mudos

// One of the Store's categories in full, opened from its card on the Store's
// front page: every game in it as a grid, laid out like the Library and
// Available (the categories as chips; LT/RT move between them). Options
// sort the grid (featured, price, discount, title) and narrow it to one
// store. A game's page shows each store's price; buying is on the phone.
SubPage {
    id: page
    property var sections: []       // store.home's sections: [{ id, title, items }]
    property int section: 0
    property string sort: "featured"
    property string store: ""        // "" every store, else steam | epic | gog
    title: qsTr("Store")
    hints: jumperHints

    readonly property var current: sections[section] || ({ title: "", items: [] })
    readonly property var sorts: [
        { value: "featured", text: qsTr("Featured") },
        { value: "price", text: qsTr("Price, lowest first") },
        { value: "discount", text: qsTr("Biggest discount") },
        { value: "title", text: qsTr("Title") },
    ]
    readonly property var stores: [
        { value: "", text: qsTr("Every store") },
        { value: "steam", text: "Steam" },
        { value: "epic", text: "Epic Games Store" },
        { value: "gog", text: "GOG" },
    ]
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }
    function best(g) { const o = g.offers || []; return o.find(x => x.store === g.best) || o[0] || {} }
    readonly property var shown: {
        let list = (current.items || []).slice()
        if (store) list = list.filter(g => (g.offers || []).some(o => o.store === store))
        if (sort === "price") {
            const cents = g => { const c = best(g).cents; return c === undefined || c < 0 ? Infinity : c }
            list.sort((a, b) => cents(a) - cents(b))
        } else if (sort === "discount") list.sort((a, b) => (b.discount || 0) - (a.discount || 0))
        else if (sort === "title") list.sort((a, b) => (a.title || "").localeCompare(b.title || ""))
        return list
    }
    onSectionChanged: { grid.currentIndex = 0; grid.positionViewAtBeginning() }
    onShownChanged: if (grid.currentIndex >= shown.length) grid.currentIndex = Math.max(0, shown.length - 1)

    function move(step) { if (sections.length > 1) section = (section + step + sections.length) % sections.length }
    function open(game) {
        if (!game) return
        page.shell.push(Qt.resolvedUrl(game.port ? "PortPage.qml" : "StoreGamePage.qml"), { shell: page.shell, game: game })
    }
    function openOptions() {
        options.rows = [
            { label: qsTr("Sort by"), value: label(sorts, sort), current: sort, choices: sorts, pick: (v) => page.sort = v },
            { label: qsTr("Store"), value: label(stores, store), current: store, choices: stores, pick: (v) => page.store = v },
        ]
        options.show()
    }
    readonly property var jumperHints: options.visible ? [] : (shown.length ? [{ button: "a", text: qsTr("Buy options") }] : [])
        .concat([{ button: "start", text: qsTr("Options") }, { button: "b", text: qsTr("Back") }])

    FocusScope {
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        focus: true
        Keys.onPressed: (event) => {
            if (event.key === Buttons.lt) { page.move(-1); event.accepted = true }
            else if (event.key === Buttons.rt) { page.move(1); event.accepted = true }
            else if (event.key === Buttons.start) { page.openOptions(); event.accepted = true }
        }

        // The chips and the cards on one panel, as the Library's and
        // Available's (GameBrowser): Liquid only for now.
        readonly property bool panelled: Theme.layout === "liquid" && Theme.bareWallpaper
        readonly property real panelInset: Math.max(0, Theme.margin - 26)
        readonly property real panelRoom: panelled ? 18 : 0
        readonly property real panelDrop: panelled ? 14 : 0
        Backing {
            target: band
            lensOwners: [chips]
            shade: 0.3
            padding: 0
            offset: Qt.point(parent.panelInset, parent.panelDrop - 16 - band.y)
            targetWidth: band.width - 2 * parent.panelInset
            targetHeight: band.height + band.y - (parent.panelDrop - 16)
            wanted: parent.panelled
        }
        ChipBar {
            id: chips
            anchors { left: parent.left; leftMargin: Theme.margin; right: countLabel.left; rightMargin: 32
                      top: parent.top; topMargin: parent.panelDrop }
            chips: page.sections.map(s => ({ name: s.title }))
            current: page.section
            onPicked: (i) => page.section = i
        }
        Halo { target: countLabel }
        Text {
            id: countLabel
            anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 12 + parent.panelDrop }
            text: (page.shown.length === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(page.shown.length)))
                  + (page.store ? ", " + page.label(page.stores, page.store) : "")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            width: Math.max(implicitWidth, 170)
            horizontalAlignment: Text.AlignRight
        }

        // The grid scrolls in a band under the chips: a card on its way out
        // is cut at the band's edge, never drawn over the chips or the hints.
        Item {
            id: band
            clip: true
            // On the panel: it ends clear of the hints below it.
            anchors { left: parent.left; right: parent.right; top: chips.bottom; bottom: parent.bottom; topMargin: 6
                      bottomMargin: parent.panelled ? 20 : 0 }
        GridView {
            id: grid
            focus: true
            readonly property real room: band.parent.panelRoom
            anchors { fill: parent; topMargin: 16; leftMargin: Theme.margin - 20 + room; rightMargin: Theme.margin - 20 + room }
            model: page.shown
            cellWidth: width / Math.max(1, Math.floor((width + 2 * room) / (Theme.surfaceStyle.material === "liquid" ? 292 : 268)))
            readonly property int rowsVisible: Math.max(1, Math.round(height / 400))
            cellHeight: Math.max(1, Math.floor(height / rowsVisible))
            snapMode: GridView.SnapToRow
            keyNavigationEnabled: true
            highlightRangeMode: GridView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: Math.max(0, height - cellHeight)
            highlightMoveDuration: Theme.normal
            cacheBuffer: 800
            CardLens { id: catGridLens; view: grid }
            delegate: Item {
                readonly property Item lensTarget: made.item ? made : null   // the card's place in the cell (it is at 0, 0 in its Loader)
                id: cell
                required property var modelData
                required property int index
                // Never clipped (docs/themes/README.md): shown while all of it is in view.
                opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                width: grid.cellWidth
                height: grid.cellHeight
                readonly property real cardH: Math.max(1, Math.min(360, grid.cellHeight - 40 - 2 * grid.room))
                // The page's cards are made over a few frames, not all in the
                // one it opens in (a grid's worth held a frame for ~90 ms):
                // each shows its empty shape until it is there (no pop-in).
                Placeholder { anchors.centerIn: parent; shape: "card"; height: cell.cardH; width: height * 2 / 3; visible: !made.item }
                Loader {
                    id: made
                    anchors.centerIn: parent
                    height: cell.cardH
                    width: height * 2 / 3
                    asynchronous: true
                    sourceComponent: StoreCard {
                        lensed: catGridLens.wanted
                        lean: catGridLens.velocity
                        neighbour: Ui.besideChosen(grid, cell.index)
                        game: cell.modelData
                        selected: grid.activeFocus && cell.index === grid.currentIndex
                        onActivated: { grid.currentIndex = cell.index; page.open(cell.modelData) }
                    }
                }
            }
            Keys.onPressed: (event) => {
                Sounds.step(grid, event)
                if (Buttons.is(event, Buttons.a)) { page.open(page.shown[currentIndex]); event.accepted = true }
            }
        }
        }
        Notice {
            visible: page.shown.length === 0
            anchors.centerIn: band
            text: page.store ? qsTr("Nothing from %1 here. Press Menu to show every store.").arg(page.label(page.stores, page.store))
                             : qsTr("Nothing here right now.")
        }
        OptionsSheet {
            id: options
            parent: page
            anchors.fill: parent
            returnFocus: grid
        }
    }
}
