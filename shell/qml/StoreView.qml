import QtQuick
import QtQuick.Effects
import QtCore
import Mudos

// Every store at once: Steam, Epic and GOG as one shop. Its front page is a
// spotlight on the headline offer (this week's free game, else the biggest
// deal), then a card per category (native versions, free to keep, deals, top
// sellers, new…) that opens it in full (StoreCategoryPage), and Search. Y
// searches every store together and the results fill a grid. A game that
// several stores sell is one card, with a dot per store; its page shows each
// store's price, and buying happens on the phone (a QR code).
// Used by the Store space (StoreTab) and the Store page (StorePage).
FocusScope {
    id: view
    property var shell
    property real sideMargin: Theme.margin    // between the edge and the first card
    property real bottomFade: 110             // soft bottom fade height (px)
    property real footRoom: 110               // below the category grid: the hints' band
    property var sections: []
    property string query: ""
    property var results: null       // null: not searching
    property bool loading: false
    property bool loaded: false
    property real loadedAt: 0
    property string error: ""
    property var unavailable: []
    property string homeRequest: ""
    property bool homeLoading: false
    property string typed: ""
    readonly property bool searching: results !== null
    readonly property bool typing: keyboard.visible
    readonly property var current: searching
        ? (grid.currentIndex >= 0 && results.length ? results[grid.currentIndex] : null)
        : (front.onSpot && spot ? spot.game : null)
    readonly property var hints: typing ? [] : (current ? [{ button: "a", text: current.port ? qsTr("Open") : qsTr("Buy options") }]
                                                : !searching && sections.length ? [{ button: "a", text: qsTr("Open") }] : [])
        .concat(!searching ? [{ button: "x", text: homeLoading ? qsTr("Refreshing…") : (unavailable.length || error) ? qsTr("Retry") : qsTr("Refresh") }] : [])
        .concat([{ button: "y", text: qsTr("Search") }])
        .concat(searching ? [{ button: "b", text: qsTr("Clear search") }] : [])

    // Progress (store.homeProgress) brings only the shelves that changed,
    // and every shelf's id in order: the rest are the ones it sent before.
    property var shelves: ({})
    function applyProgress(p) {
        if (!p.order) { applyHome(p); return }
        for (const s of p.sections || []) shelves[s.id] = s
        applyHome({ sections: p.order.map(id => shelves[id]).filter(s => !!s), unavailable: p.unavailable })
    }
    function isExpired(iso) {
        if (!iso) return false
        const t = Date.parse(iso)
        return !isNaN(t) && t <= Date.now()
    }
    function isStale() {
        if (!loaded || sections.length === 0 || (Date.now() - loadedAt >= 30 * 60 * 1000)) return true
        const free = sections.find(x => x.id === "free")
        if (free && (free.items || []).some(it => (it.offers || []).some(o => o.freeToKeep && isExpired(o.until))))
            return true
        const soon = sections.find(x => x.id === "soon")
        if (soon && (soon.items || []).some(it => it.freeFrom && isExpired(it.freeFrom)))
            return true
        return false
    }
    function applyHome(r) {
        // the chosen category stays chosen as the stores answer one by one
        const was = (sections[categories.currentIndex] || {}).id
        const search = sections.length > 0 && categories.currentIndex >= sections.length
        // The daemon's port sections (bring your game, console classics) are
        // one category here: Recomps & Ports, first.
        const all = r.sections || []
        const ports = all.filter(x => String(x.id).startsWith("ports"))
        const rest = all.filter(x => !String(x.id).startsWith("ports"))
        const merged = ports.length ? [{ id: "ports", title: qsTr("Remade classics"),
                                         items: [].concat(...ports.map(x => x.items || [])) }] : []
        sections = merged.concat(rest)
        unavailable = r.unavailable || []
        loadedAt = Date.now()
        syncCards()
        const index = search ? sections.length : sections.findIndex(s => s.id === was)
        categories.currentIndex = Math.max(0, index)
    }
    // ---- the category cards, kept in place (no pop-in) -------------------------
    // One entry per card, by key: as the stores answer one by one, a card
    // that is there already keeps its delegate (its art is not reloaded) and a
    // new one takes the place of an empty card. Until the stores answer, the
    // grid shows as many empty cards as it had last time (remembered), so it
    // has its final shape from the start.
    ListModel { id: cardModel }
    property Settings remembered: Settings { category: "store"; property int cards: 8 }
    readonly property var cardKeys: {
        const keys = sections.map(x => String(x.id))
        if (homeLoading)
            for (let i = keys.length; i < remembered.cards - 1; i++) keys.push("wait-" + i)
        keys.push("search")
        return keys
    }
    function syncCards() {
        const keys = cardKeys
        for (let i = 0; i < keys.length; i++) {
            if (i < cardModel.count && cardModel.get(i).key === keys[i]) continue
            let j = -1
            for (let k = i + 1; k < cardModel.count; k++) if (cardModel.get(k).key === keys[i]) { j = k; break }
            if (j >= 0) cardModel.move(j, i, 1)
            else if (i < cardModel.count && String(cardModel.get(i).key).startsWith("wait-")) cardModel.set(i, { key: keys[i] })
            else cardModel.insert(i, { key: keys[i] })
        }
        while (cardModel.count > keys.length) cardModel.remove(cardModel.count - 1)
        // Empty cards go in ahead of Search: the selection stays on the first.
        if (!sections.length) categories.currentIndex = 0
        if (!homeLoading && sections.length) remembered.cards = keys.length
    }
    onCardKeysChanged: syncCards()
    function cardFor(key) {
        if (key === "search") return { search: true, title: qsTr("Search"), line: qsTr("Every store at once"), items: [] }
        const x = sections.find(s => String(s.id) === key)
        return x ? { id: x.id, title: x.title, items: x.items, line: categoryLine(x) } : { wait: true, title: "", line: "", items: [] }
    }

    function load(force) {
        if (homeLoading) return
        force = !!force
        const initial = !view.loaded || view.sections.length === 0
        homeLoading = true
        if (initial) shelves = ({})
        error = ""
        homeRequest = String(Date.now()) + String(Math.random())
        const request = homeRequest
        Backend.call("store.home", { requestId: initial ? request : "", force: force }, (r, err) => {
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
        // The results' page at once, its cards empty until they come.
        results = []
        grid.forceActiveFocus()
        const asked = query
        Backend.call("store.search", { query: query }, (r, err) => {
            if (view.query !== asked) return
            view.loading = false
            if (err) { view.shell.toast(err, "bad"); view.clearSearch(); return }
            view.results = r.items || []
            grid.currentIndex = 0
            grid.positionViewAtBeginning()
            grid.forceActiveFocus()
            Motion.cue("regroup", { direction: "diagonal" })
        })
    }
    function clearSearch() {
        results = null
        query = ""
        front.forceActiveFocus()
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
            if (method === "store.homeProgress" && (!view.loaded || view.sections.length === 0)
                && params.requestId === view.homeRequest && view.homeLoading)
                view.applyProgress(params)
            if (method === "store.changed" && view.loaded && !view.homeLoading)
                view.load(false)
            if (method === "network.changed" && params && params.online && view.visible && view.loaded
                && !view.homeLoading && (view.isStale() || view.unavailable.length || view.error))
                view.load(false)
            if (view.loaded && !view.homeLoading && (method === "romm.indexChanged" || method === "ports.changed"
                                                 || method === "companion.fulfilled")) view.load(false)
        }
    }
    // The shops are visited the first time the view is shown, and refreshed when stale.
    onVisibleChanged: if (visible && !homeLoading && isStale()) load(false)
    Component.onCompleted: if (visible) load(false)

    Keys.onPressed: (event) => {
        if (keyboard.visible) return
        if (event.key === Buttons.y) { openKeyboard(); event.accepted = true }
        else if (!searching && event.key === Buttons.x) { if (!homeLoading) load(true); event.accepted = true }
        else if (searching && (event.key === Buttons.x || Buttons.is(event, Buttons.b))) { clearSearch(); event.accepted = true }
    }

    // ---- the front page: a spotlight, then a card per category -----------------
    // The headline offer: this week's free game, else the biggest deal, else
    // the top seller, else the first game of the first category.
    readonly property var spot: {
        const sec = id => view.sections.find(x => x.id === id)
        const first = id => { const x = sec(id); return x && x.items.length ? x.items[0] : null }
        const best = g => { const o = g.offers || []; return o.find(x => x.store === g.best) || o[0] || {} }
        const freeSec = sec("free")
        let g = freeSec ? (freeSec.items || []).find(it => {
            const o = best(it)
            return o.freeToKeep ? !view.isExpired(o.until) : !(it.offers || []).some(x => x.freeToKeep && view.isExpired(x.until))
        }) || null : null
        if (g) {
            const o = best(g)
            return { game: g, kicker: qsTr("Free to keep"),
                     line: o.until ? qsTr("Free on %1 until %2").arg(Format.providerName(o.store)).arg(Format.date(new Date(o.until)))
                                   : qsTr("Free on %1").arg(Format.providerName(o.store)) }
        }
        g = first("deals")
        if (g) {
            const o = best(g)
            return { game: g, kicker: qsTr("Deal"),
                     line: "−" + (g.discount || o.discount || 0) + "%, " + (o.price || "") + (o.original ? " " + qsTr("(was %1)").arg(o.original) : "") }
        }
        g = first("top")
        if (g) return { game: g, kicker: qsTr("Top seller"), line: best(g).price || "" }
        const any = view.sections.find(x => x.items.length)
        return any ? { game: any.items[0], kicker: any.title, line: best(any.items[0]).price || "" } : null
    }
    // What a category's card says under its name.
    function categoryLine(sec) {
        const items = sec.items || [], n = items.length
        const count = n === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(n))
        if (sec.id === "deals") {
            const most = Math.max(0, ...items.map(g => g.discount || 0))
            return most > 0 ? qsTr("Up to %1% off").arg(most) : count
        }
        if (sec.id === "soon" && n && items[0].freeFrom)
            return qsTr("Free from %1").arg(Format.date(new Date(items[0].freeFrom)))
        return count
    }
    function openCategory(i) {
        view.shell.push(Qt.resolvedUrl("StoreCategoryPage.qml"), { shell: view.shell, sections: view.sections, section: i })
    }

    FocusScope {
        id: front
        anchors.fill: parent
        // Shown from the start, in its final shape: empty cards and an empty
        // spotlight until the stores answer (no pop-in).
        visible: !view.searching && (view.sections.length > 0 || view.homeLoading)
        focus: !view.searching
        readonly property bool onSpot: spotlight.activeFocus

        Halo { target: note; visible: note.visible }
        Text {   // stores that could not be reached
            id: note
            // In the foot, beside the hints: it never pushes the page down.
            x: view.sideMargin
            width: Math.min(parent.width * 0.5, parent.width - 2 * view.sideMargin)
            y: parent.height - view.footRoom / 2 - height / 2 - 4
            visible: view.unavailable.length > 0 || !!view.error
            text: view.error || qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
            wrapMode: Text.WordWrap   // wrapped, never shrunk or cut (OBS-12)
            maximumLineCount: 2
            elide: Text.ElideRight
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }

        Item {
            id: spotlight
            focus: !!view.spot
            // Its room is kept while the stores answer (an empty spotlight);
            // only if none of them has a game at all does it go.
            visible: !!view.spot || view.homeLoading
            x: view.sideMargin
            y: 12
            width: parent.width - 2 * view.sideMargin
            height: visible ? 340 : 0
            readonly property bool selected: activeFocus
            Placeholder {
                anchors.fill: parent
                shape: "panel"
                visible: !view.spot
            }
            scale: selected ? 1.015 : 1
            Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
            LiquidGlass {
                visible: Theme.surfaceStyle.material === "liquid" && !!view.spot
                anchors { fill: parent; margins: -8 }
                radius: Theme.radiusLarge + 8
                bevel: 18
                refraction: spotlight.selected ? 64 : 36
                aberration: spotlight.selected ? 1.1 : 0.6
                frost: 2
                shine: spotlight.selected ? 1.3 : 0.8
                tint: spotlight.selected ? Theme.fade(Theme.accent, 0.16) : Qt.rgba(1, 1, 1, 0.05)
            }
            Rounded {
                anchors.fill: parent
                radius: Theme.radiusLarge
                visible: !!view.spot
                Rectangle { anchors.fill: parent; color: Theme.surface }
                GameArt {
                    anchors.fill: parent
                    kind: "hero"
                    readonly property var g: view.spot ? view.spot.game : null
                    art: g ? ({ cover: (g.art || {}).cover || "", landscape: (g.art || {}).wide || "",
                                hero: (g.art || {}).hero || (g.art || {}).wide || "" }) : ({})
                    title: g ? g.title || "" : ""
                    provider: g && g.port ? "ports" : "other"
                }
                Rectangle {   // the words sit on a shade, not on the art
                    anchors.fill: parent
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Theme.fade(Theme.scrim, 0.9) }
                        GradientStop { position: 0.45; color: Theme.fade(Theme.scrim, 0.55) }
                        GradientStop { position: 0.75; color: "transparent" }
                    }
                }
            }
            // the words: outside the rounded layer, on its shade
            Column {
                visible: !!view.spot
                anchors { left: parent.left; leftMargin: 48; verticalCenter: parent.verticalCenter }
                width: Math.min(760, parent.width * 0.55)
                spacing: 10
                Text {
                    text: view.spot ? view.spot.kicker.toUpperCase() : ""
                    color: Theme.accentText
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.Bold
                    font.letterSpacing: 2
                }
                Text {
                    width: parent.width
                    text: view.spot ? view.spot.game.title || "" : ""
                    color: "white"
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textTitle
                    font.weight: Font.Bold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    visible: text !== ""
                    text: view.spot ? view.spot.line : ""
                    color: Qt.rgba(1, 1, 1, 0.85)
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    elide: Text.ElideRight
                }
            }
            FocusRing { anchors.fill: parent; radius: Theme.radiusLarge; visible: spotlight.selected }
            TapHandler { onTapped: { Ui.touchMode = true; spotlight.forceActiveFocus(); view.open(view.spot.game) } }
            Keys.onPressed: (event) => {
                if (Buttons.is(event, Buttons.a)) { view.open(view.spot.game); event.accepted = true }
                else if (event.key === Qt.Key_Down) { categories.forceActiveFocus(); event.accepted = true }
            }
        }

        // The categories as a grid as wide as the spotlight, four across (three
        // where the page is narrow: Blades, between its edges), its
        // rows sharing the height left under it (no sideways scrolling).
        GridView {
            id: categories
            focus: !view.spot
            interactive: false
            x: spotlight.x - gap / 2
            width: spotlight.width + gap
            y: spotlight.y + spotlight.height + (spotlight.visible ? 32 : 0) - gap / 2
            height: Math.max(0, parent.height - y - view.footRoom + gap / 2)
            readonly property real gap: 44   // room for the chosen tile's lens beside its neighbours' glass
            readonly property int columns: width / 4 - gap < 340 ? 3 : 4
            // Rows as many as last time (remembered): the cards keep their size
            // as the stores answer.
            readonly property int rows: Math.max(1, Math.ceil(Math.max(cardModel.count, view.remembered.cards) / columns))
            cellWidth: width / columns
            cellHeight: Math.min(260, height / rows)
            model: cardModel
            keyNavigationEnabled: true
            CardLens { id: catLens; view: categories }
            delegate: Item {
                readonly property Item lensTarget: catCard
                id: slot
                required property string key
                required property int index
                readonly property var modelData: view.cardFor(key)
                width: categories.cellWidth
                height: categories.cellHeight
                Placeholder {   // a store still to answer
                    visible: !!slot.modelData.wait
                    shape: "card"
                    anchors.centerIn: parent
                    width: parent.width - categories.gap
                    height: parent.height - categories.gap
                }
                StoreCategoryCard {
                    id: catCard
                    visible: !slot.modelData.wait
                    lensed: catLens.wanted
                    lean: catLens.velocity
                    neighbour: Ui.besideChosen(categories, parent.index)
                    anchors.centerIn: parent
                    width: parent.width - categories.gap
                    height: parent.height - categories.gap
                    title: slot.modelData.title
                    line: slot.modelData.line
                    items: slot.modelData.items
                    search: !!slot.modelData.search
                    selected: categories.activeFocus && slot.index === categories.currentIndex
                    onActivated: { categories.currentIndex = slot.index; categories.forceActiveFocus(); categories.activate() }
                }
            }
            function activate() {
                const c = currentIndex >= 0 && currentIndex < cardModel.count ? view.cardFor(cardModel.get(currentIndex).key) : null
                if (!c || c.wait) return
                if (c.search) view.openKeyboard()
                else view.openCategory(currentIndex)
            }
            Keys.onPressed: (event) => {
                Sounds.step(categories, event)
                if (Buttons.is(event, Buttons.a)) { activate(); event.accepted = true }
                else if (event.key === Qt.Key_Up && spotlight.visible && currentIndex < columns) { spotlight.forceActiveFocus(); event.accepted = true }
            }
        }
    }

    // ---- search results: a grid that fits the view -----------------------------
    // Search results scroll in a band above the hints: a card on its way out
    // is cut at the band's edge, never drawn over the tabs or the hints.
    Item {
        id: resultsBand
        clip: true
        anchors { fill: parent; bottomMargin: view.footRoom - 8 }
        visible: view.searching
    GridView {
        id: grid
        anchors { fill: parent; leftMargin: Math.max(0, view.sideMargin - 16); rightMargin: Math.max(0, view.sideMargin - 16) }
        visible: view.searching
        focus: view.searching
        topMargin: 12
        bottomMargin: 20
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
            text: view.loading ? qsTr("Searching for “%1”…").arg(view.query)
                  : view.results && view.results.length ? qsTr("Results for “%1”").arg(view.query) : qsTr("Nothing found for “%1”").arg(view.query)
            color: Theme.text
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
        }
        }
        CardLens { id: resultLens; view: grid }
        // Empty cards while the stores are searched (no pop-in).
        Grid {
            parent: grid.contentItem
            visible: view.loading && grid.count === 0
            y: 56
            columns: grid.columns
            Repeater {
                model: grid.columns * Math.max(1, Math.floor((grid.height - 56) / grid.cellHeight))
                Item {
                    width: grid.cellWidth
                    height: grid.cellHeight
                    Placeholder {
                        anchors.centerIn: parent
                        shape: "card"
                        width: parent.width - 32
                        height: parent.height - 36
                    }
                }
            }
        }
        delegate: Item {
            readonly property Item lensTarget: resultCard
            required property var modelData
            required property int index
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            StoreCard {
                id: resultCard
                lensed: resultLens.wanted
                lean: resultLens.velocity
                neighbour: Ui.besideChosen(grid, parent.index)
                anchors.centerIn: parent
                game: parent.modelData
                selected: grid.activeFocus && parent.index === grid.currentIndex
            }
        }
        Keys.onPressed: (event) => {
            Sounds.step(grid, event)
            if (Buttons.is(event, Buttons.a)) { view.open(view.current); event.accepted = true }
        }
    }
    }

    Notice {   // failed, or nothing at all (while loading: the empty cards)
        anchors.centerIn: parent
        visible: !view.searching && view.sections.length === 0 && !view.homeLoading
        text: view.error ? qsTr("Could not load the Store. Press X to retry.")
                : view.unavailable.length ? qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
                : qsTr("No offers right now. Press Y to search every store.")
    }
    BusyDots {   // a search or background refresh on its way, over what is shown
        anchors { right: parent.right; rightMargin: view.sideMargin; top: parent.top }
        visible: (view.searching && view.loading) || (view.homeLoading && view.loaded && view.sections.length > 0)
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
            text: view.typed ? view.typed + "▏" : qsTr("Search every store")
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
        function close() { visible = false; (view.searching ? grid : front).forceActiveFocus() }
        onTyped: (text) => view.typed = view.typed + text
        onBackspace: view.typed = view.typed.slice(0, -1)
        onEnter: { close(); view.search(view.typed) }
        onClosed: close()
    }
}
