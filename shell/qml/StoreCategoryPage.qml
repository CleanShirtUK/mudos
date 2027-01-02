import QtQuick
import Mudos

// One of the Store's categories in full, opened from its card on the Store's
// front page: every game in it as a grid, laid out like the Library's (the
// chosen game's facts down the left, a line each; B for the others). Options
// sort the grid (featured, price, discount, title) and narrow it to one
// store. A game's page shows each store's price; buying is on the phone.
SubPage {
    zone: "store"
    id: page
    property var sections: []       // store.home's sections: [{ id, title, items }]
    property int section: 0
    property string sort: "featured"
    property string store: ""        // "" every store, else steam | epic | gog
    title: current.title || qsTr("Store")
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

    // What it costs and where, a fact a line.
    function factsOf(g) {
        if (!g) return []
        if (g.appStore) return [
            { icon: "bag", text: g.appKind === "apk" ? qsTr("Android APK") : qsTr("Flathub") },
            { icon: "tools", text: g.category || "" },
            { icon: "check", text: g.installed ? qsTr("Installed") : "", tone: "good" },
            { icon: "info", text: g.summary || "" },
        ]
        if (g.port) return [{ icon: "tools", text: g.port.project ? qsTr("By %1").arg(g.port.project) : "" }]
            .concat((g.port.consoles || []).map(c => ({ icon: "gamepad", text: c })), [{ icon: "info", text: g.port.designation || "" }])
        const o = best(g)
        return [{ icon: "check", text: (g.owned || []).length ? qsTr("Owned") : "", tone: "good" },
                { icon: "tag", text: g.discount > 0 ? qsTr("%1% off").arg(Format.number(g.discount)) : "" },
                { icon: "cart", text: o.original ? qsTr("%1, was %2").arg(o.price || "").arg(o.original) : o.price || "" },
                { icon: "calendar", text: o.until ? qsTr("Until %1").arg(Format.date(new Date(o.until))) : "" }]
            .concat((g.offers || []).map(x => ({ icon: "bag", text: Format.providerName(x.store) })))
    }
    function open(game) {
        if (!game) return
        const target = game.appStore ? "StoreAppPage.qml" : (game.port ? "PortPage.qml" : "StoreGamePage.qml")
        page.shell.push(Qt.resolvedUrl(target), { shell: page.shell, game: game })
    }
    function openOptions() {
        options.rows = [
            { label: qsTr("Sort by"), value: label(sorts, sort), current: sort, choices: sorts, pick: (v) => page.sort = v },
            { label: qsTr("Store"), value: label(stores, store), current: store, choices: stores, pick: (v) => page.store = v },
        ]
        options.show()
    }
    readonly property var jumperHints: {
        if (options.visible) return []
        const sel = shown[grid.currentIndex] || null
        const action = sel && (sel.port || sel.appStore) ? qsTr("Open") : qsTr("Buy options")
        return (shown.length ? [{ button: "a", text: action }] : [])
            .concat([{ button: "start", text: qsTr("Options") }, { button: "b", text: qsTr("Back") }])
    }

    FocusScope {
        anchors.fill: parent
        anchors.leftMargin: -Theme.margin
        anchors.rightMargin: -Theme.margin
        focus: true
        Keys.onPressed: (event) => {
            if (event.key === Buttons.start) { page.openOptions(); event.accepted = true }
        }

        Halo { target: pane }
        Column {
            id: pane
            anchors { left: parent.left; leftMargin: Theme.margin; top: parent.top; topMargin: 8 + grid.fit.gapY / 2 }
            width: 420
            spacing: 40
            Facts {
                width: parent.width
                ink: Theme.textDim
                items: [{ icon: "library", text: Format.games(page.shown.length) },
                        { icon: "bag", text: page.store ? page.label(page.stores, page.store) : "" },
                        { icon: "sort", text: page.sort === "featured" ? "" : page.label(page.sorts, page.sort) }]
            }
            Column {
                width: parent.width
                spacing: 20
                readonly property var g: page.shown[grid.currentIndex] || null
                visible: !!g
                Text {
                    width: parent.width
                    text: parent.g ? parent.g.title || "" : ""
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.Bold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 4
                    elide: Text.ElideRight
                }
                Facts {
                    width: parent.width
                    items: page.factsOf(parent.g)
                }
            }
        }

        // The grid scrolls in a band beside it: a card on its way out
        // is cut at the band's edge, never drawn over the title or the hints.
        Item {
            id: band
            clip: true
            anchors { left: pane.right; leftMargin: 24; right: parent.right; top: parent.top; bottom: parent.bottom }
        GridView {
            id: grid
            focus: true
            readonly property var fit: Ui.gridFit(band.width - 24 - Theme.margin, band.height - 8, Theme.cardGap)
            x: 24 - fit.gapX / 2
            y: 8
            width: fit.width
            height: fit.height
            model: page.shown
            cellWidth: fit.cellWidth
            cellHeight: fit.cellHeight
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
                readonly property real cardH: grid.fit.cardHeight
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
                        caption: false   // named beside the grid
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
