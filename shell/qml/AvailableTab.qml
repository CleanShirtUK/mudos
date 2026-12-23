import QtQuick
import QtQuick.Effects
import Mudos

// Everything you can install with one press: native versions of games you
// own (first), then one shelf per provider of what you own and have not
// installed, with its account state, and free games. Every provider shelf
// opens with a "View All" card before the games; Refresh searches the stores.
FocusScope {
    id: tab
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property real footer: 0
    readonly property real side: footer > 0 ? 38 : Theme.margin
    // Native versions (ports, recompilations) whose game is owned and at hand:
    // one press installs them (and the game, if need be). From ports.ready.
    property var readyPorts: []
    property bool portsLoading: false
    property bool portsUnavailable: false
    // Only the first check says so above the shelves: later ones (after
    // every finished job) ran quietly, but the note appearing and going
    // moved every shelf and faded the top edge for a moment (FB-03).
    property bool portsChecked: false
    function loadReadyPorts() {
        if (portsLoading) return
        portsLoading = true
        Backend.call("ports.ready", {}, (r, err) => {
            tab.portsLoading = false
            tab.portsChecked = true
            tab.portsUnavailable = !!err
            if (err) return
            // The same list again changes nothing (no rows rebuilt).
            const next = r || []
            if (JSON.stringify(next) !== JSON.stringify(tab.readyPorts)) tab.readyPorts = next
        })
    }
    Component.onCompleted: { syncShelves(); loadReadyPorts() }
    onVisibleChanged: if (visible) loadReadyPorts()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "ports.changed" || method === "romm.indexChanged"
                || (method === "job.changed" && params && params.state === "done")) tab.loadReadyPorts()
        }
    }
    readonly property var shelfList: {
        Backend.providers
        const list = Sources.available()
        return tab.readyPorts.length ? [{ ports: true }].concat(list) : list
    }
    // The shelves, by key, in a model changed in place (FB-03): any store's
    // state changing (updating, signed in, a count) made a new shelfList,
    // and handing that to the ListView rebuilt every shelf and put the
    // selection back on the first line while the player was further down.
    // Now a shelf that stays keeps its row and its place; only shelves that
    // come or go are inserted or removed, and each reads its current data
    // from shelfInfo.
    function shelfKey(s) { return s.ports ? "ports" : s.provider.id + "/" + (s.platform ? s.platform.id : "") }
    property var shelfInfo: ({})
    ListModel { id: shelfModel }
    function syncShelves() {
        const next = tab.shelfList, info = {}
        const keys = next.map(shelfKey)
        next.forEach((s, i) => info[keys[i]] = s)
        tab.shelfInfo = info
        for (let i = shelfModel.count - 1; i >= 0; i--)
            if (!(shelfModel.get(i).key in info)) shelfModel.remove(i)
        for (let i = 0; i < keys.length; i++) {
            if (i < shelfModel.count && shelfModel.get(i).key === keys[i]) continue
            let from = -1
            for (let j = i + 1; j < shelfModel.count; j++) if (shelfModel.get(j).key === keys[i]) { from = j; break }
            if (from >= 0) shelfModel.move(from, i, 1)
            else shelfModel.insert(i, { key: keys[i] })
        }
    }
    onShelfListChanged: syncShelves()
    readonly property var noProvider: ({ id: "", name: "", available: true, needsAccount: false })
    readonly property bool anyRefreshing: Backend.providers.some(p => !!p.refreshing)

    // A native version opens on its game's page when the game is in the
    // library (PortPage does that), else on its own page.
    function openPort(card) {
        tab.shell.push(Qt.resolvedUrl("PortPage.qml"), { shell: tab.shell, game: card })
    }
    function refreshAll() {
        Backend.call("library.refresh", {})
        loadReadyPorts()
        if (tab.shell) tab.shell.toast("Refreshing your game stores…", "info")
    }

    function openSearch() {
        tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
            shell: tab.shell,
            title: qsTr("Search available"),
            settingsKey: "available-search",
            availableMode: true,
            view: "grid",
            startSearch: true
        })
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) {
            tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                shell: tab.shell, title: "Everything available", settingsKey: "available-all", view: "groups" })
            event.accepted = true
        } else if (event.key === Buttons.y) {
            openSearch()
            event.accepted = true
        } else if (event.key === Buttons.x) {
            refreshAll()
            event.accepted = true
        }
    }

    ListView {
        id: shelves
        focus: true
        anchors {
            fill: parent
            topMargin: tab.topInset
            leftMargin: tab.footer > 0 ? -28 : 0
            rightMargin: tab.footer > 0 ? -28 : 0
            bottomMargin: tab.footer > 0 ? tab.footer + 4 : 0
        }
        model: shelfModel
        spacing: 24
        topMargin: 8
        // Never clipped (docs/themes/README.md, "Never clip"): each shelf's
        // title, action and row show while all of them is in view, above the
        // hints, and fade out whole when not (Ui.fits).
        readonly property real foot: tab.footer > 0 ? tab.footer + 12 : 104
        function shows(shelf, item, inset) {
            return Ui.fits(shelf.y + item.y + inset, item.height - 2 * inset, contentY, height - foot)
        }
        keyNavigationEnabled: true
        highlightRangeMode: ListView.NoHighlightRange
        // whole shelves at a time (Ui.wholeScroll), never one cut by the top
        function reveal() { const y = Ui.wholeScroll(shelves, height - foot); if (Math.abs(y - contentY) > 0.5) { glide.to = y; glide.restart() } }
        onCurrentIndexChanged: Qt.callLater(reveal)
        onHeightChanged: Qt.callLater(reveal)
        NumberAnimation { id: glide; target: shelves; property: "contentY"; duration: Theme.normal; easing.type: Easing.OutCubic }
        bottomMargin: tab.footer > 0 ? 116 : 140
        cacheBuffer: 1600
        // What this space is, next to Library (installed) and Store (new games).
        header: Item {   // its height from the text's: on the Text itself that looped
            width: shelves.width
            height: visible ? note.implicitHeight + 20 : 0
            visible: tab.portsUnavailable || (tab.portsLoading && !tab.portsChecked)
            Backing { target: note; padding: 14; targetWidth: Math.min(note.width, note.contentWidth) }
            Text {
                id: note
                x: tab.side
                width: parent.width - 2 * tab.side
                text: tab.portsLoading ? qsTr("Checking native versions…") : qsTr("Native ports unavailable. Press X to retry.")
                wrapMode: Text.WordWrap   // wrapped, never shrunk or cut (OBS-12)
                maximumLineCount: 2
                elide: Text.ElideRight
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }

        delegate: FocusScope {
            id: shelf
            required property string key
            required property int index
            readonly property var modelData: tab.shelfInfo[key] || ({})
            // The native-versions shelf: store cards, no provider.
            readonly property bool portsShelf: !!modelData.ports
            readonly property var provider: modelData.provider || tab.noProvider
            readonly property var platform: modelData.platform || null
            readonly property bool signedOut: provider.needsAccount && !provider.account
            // Signed out with nothing to show: only the sign-in action. A
            // publisher's Game Pass titles are listed signed out too (their
            // pages say to sign in), so its shelf keeps its games.
            readonly property bool signInOnly: signedOut && games.count === 0
            readonly property bool onViewAll: row.visible && row.currentIndex === 0 && games.count > 0
            readonly property var focusGame: row.visible && row.currentIndex > 0 && games.count
                                             ? games.get(row.currentIndex - 1) : null
            // The native versions row starts with View All too (index 0): every
            // native version, not only those ready for games at hand.
            readonly property bool onPortsAll: portsShelf && portRow.currentIndex === 0
            readonly property var focusPort: portsShelf && portRow.currentIndex > 0 ? tab.readyPorts[portRow.currentIndex - 1] : null
            width: shelves.width
            height: header.height + 8 + (portsShelf ? Ui.shelfRowHeight + 8 : signInOnly || !provider.available || games.count === 0 ? 150 : Ui.shelfRowHeight + 8)
            focus: ListView.isCurrentItem

            function openAll() {
                if (shelf.portsShelf) {
                    tab.shell.push(Qt.resolvedUrl("PortsBrowsePage.qml"), { shell: tab.shell, ports: tab.readyPorts })
                    return
                }
                tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                    shell: tab.shell,
                    title: Sources.shelfName(shelf),
                    provider: shelf.provider.id,
                    platform: shelf.platform ? shelf.platform.id : ""
                })
            }

            GameFilter {
                id: games
                provider: shelf.portsShelf ? "-" : shelf.provider.id
                platform: shelf.platform ? shelf.platform.id : ""
                notInstalledOnly: true
                onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex > count)) row.currentIndex = 0
            }

            // Title, then what the shelf holds or why it is empty, wrapped
            // under it (OBS-12: beside it, a long line ran off the screen).
            ShelfHeader {
                id: header
                opacity: shelves.shows(shelf, header, 0) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                x: tab.side
                width: shelf.width - 2 * tab.side
                title: shelf.portsShelf ? qsTr("Native versions of games you own") : Sources.shelfName(shelf)
                subtitle: shelf.portsShelf ? qsTr("Often sharper and smoother. One press installs it, and the game too if needed")
                    : shelf.platform ? qsTr("%1 · %2").arg(shelf.provider.name).arg((shelf.platform.games === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(shelf.platform.games))))
                    : shelf.provider.id === "flatpak" ? qsTr("Free games from Flathub")
                    : !shelf.provider.available ? shelf.provider.reason
                    : shelf.signedOut && games.count
                      ? qsTr("Included with Game Pass · sign in to %1 to install").arg(shelf.provider.name)
                        + " · " + (games.count === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(games.count)))
                    : (shelf.provider.account ? qsTr("Signed in as %1").arg(shelf.provider.account.name) : "")
                      + (shelf.provider.account && (shelf.provider.refreshing || shelf.provider.error || games.count) ? " · " : "")
                      + (shelf.provider.refreshing ? qsTr("Updating…")
                         : shelf.provider.error ? qsTr("Could not update: %1").arg(shelf.provider.error)
                         : games.count ? (games.count === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(games.count))) : "")
                subtitleColor: shelf.provider.error || !shelf.provider.available ? Theme.warn : Theme.textDim
            }

            // Signed out / unavailable: one clear action instead of an empty shelf.
            Rectangle {
                id: action
                opacity: shelves.shows(shelf, action, 0) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                visible: !shelf.portsShelf && (shelf.signInOnly || !shelf.provider.available || games.count === 0)
                focus: visible
                x: tab.side
                anchors.top: header.bottom
                anchors.topMargin: 12
                width: 760
                height: 120
                radius: Theme.radius
                color: activeFocus ? Theme.surfaceHigh : Theme.surface
                border.width: activeFocus ? Theme.focusWidth : 0
                border.color: Theme.accent
                Text {
                    anchors { left: parent.left; leftMargin: 32; verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 32 }
                    text: !shelf.provider.available ? "Not available on this console yet"
                        : shelf.signedOut ? "Sign in to " + shelf.provider.name
                        : shelf.provider.refreshing ? qsTr("Checking your library…")
                        : shelf.provider.error ? qsTr("Retry %1").arg(shelf.provider.name)
                        : qsTr("Nothing left to install")
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a) && shelf.signedOut && shelf.provider.available) {
                        tab.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: tab.shell, provider: shelf.provider })
                        event.accepted = true
                    } else if (Buttons.is(event, Buttons.a) && shelf.provider.error && shelf.provider.available && !shelf.provider.refreshing) {
                        Backend.call("library.refresh", { provider: shelf.provider.id })
                        event.accepted = true
                    }
                }
            }

            ListView {
                id: row
                opacity: shelves.shows(shelf, row, 6) ? 1 : 0   // its cards: the row less the room they grow into
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                visible: !action.visible && !shelf.portsShelf
                focus: visible
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: Ui.shelfRowHeight
                orientation: ListView.Horizontal
                clip: true
                // the ends fade where the screen cuts a card; in a panel none is cut
                layer.enabled: visible && Theme.bareWallpaper && (!atXBeginning || !atXEnd)
                layer.effect: MultiEffect { maskEnabled: true; maskSource: rowFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
                leftMargin: tab.side
                rightMargin: tab.side
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                // Index 0 is the "View All" card; indices 1..count are the games.
                model: games.count > 0 ? games.count + 1 : 0
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: tab.side
                preferredHighlightEnd: width - tab.side - Ui.shelfCardWidth
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: Item {
                    id: slot
                    opacity: Ui.across(x, width, row, Theme.bareWallpaper) ? 1 : 0   // never cut but at the screen's edge
                    Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                    required property int index
                    readonly property bool isViewAll: index === 0
                    readonly property var itemGame: { games.revision; return index > 0 ? games.get(index - 1) : ({}) }
                    readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
                    width: Ui.shelfCardWidth
                    height: row.height
                    z: isSel ? 2 : 1

                    ViewAllCard {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: slot.isViewAll
                        title: "View All"
                        count: games.count
                        selected: slot.isSel
                    }
                    GameCard {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: !slot.isViewAll
                        game: slot.itemGame
                        storeShown: !shelf.portsShelf      // a row per store, named above it
                        readonly property var job: slot.itemGame && slot.itemGame.id ? tab.shell.jobFor(slot.itemGame.id) : null
                        progress: job ? job.progress : -2
                        selected: slot.isSel
                    }
                }
                Keys.onPressed: (event) => {
                    if (currentIndex === 0) {
                        if (Buttons.is(event, Buttons.a)) {
                            shelf.openAll()
                            event.accepted = true
                        }
                        return
                    }
                    const g = games.get(currentIndex - 1)
                    if (!g || !g.id) return
                    if (Buttons.is(event, Buttons.a)) {
                        tab.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: tab.shell, gameId: g.id })
                        event.accepted = true
                    }
                }
            }
            ListView {
                id: portRow
                opacity: shelves.shows(shelf, portRow, 6) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                visible: shelf.portsShelf
                focus: visible
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: Ui.shelfRowHeight
                orientation: ListView.Horizontal
                clip: true
                leftMargin: tab.side
                rightMargin: tab.side
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                model: shelf.portsShelf ? tab.readyPorts.length + 1 : 0
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: tab.side
                preferredHighlightEnd: width - tab.side - Ui.shelfCardWidth
                highlightMoveDuration: Theme.normal
                delegate: Item {
                    id: pslot
                    opacity: Ui.across(x, width, portRow, Theme.bareWallpaper) ? 1 : 0   // never cut but at the screen's edge
                    Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                    required property int index
                    readonly property bool isViewAll: index === 0
                    readonly property var port: index > 0 ? tab.readyPorts[index - 1] : null
                    readonly property bool isSel: ListView.isCurrentItem && portRow.activeFocus
                    width: Ui.shelfCardWidth
                    height: portRow.height
                    z: isSel ? 2 : 1
                    ViewAllCard {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: pslot.isViewAll
                        title: "View All"
                        count: tab.readyPorts.length
                        selected: pslot.isSel
                    }
                    StoreCard {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: !pslot.isViewAll
                        game: pslot.port || ({})
                        selected: pslot.isSel
                        onActivated: {
                            portRow.currentIndex = pslot.index
                            if (pslot.port) tab.openPort(pslot.port)
                        }
                    }
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a) && shelf.onPortsAll) {
                        shelf.openAll()
                        event.accepted = true
                    } else if (Buttons.is(event, Buttons.a) && shelf.focusPort) {
                        tab.openPort(shelf.focusPort)
                        event.accepted = true
                    }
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


    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        readonly property var shelf: shelves.currentItem
        hints: {
            const sh = shelf, g = sh ? sh.focusGame : null
            const searchHint = { button: "y", text: qsTr("Search") }
            const refreshHint = { button: "x", text: tab.anyRefreshing ? "Refreshing…" : "Refresh" }
            if (sh && sh.onPortsAll)
                return [{ button: "a", text: "View all" }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.portsShelf)
                return [{ button: "a", text: "Open" }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.onViewAll)
                return [{ button: "a", text: "View all" }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            if (g && g.id)
                return [{ button: "a", text: "Open" }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.signedOut && sh.provider.available)
                return [{ button: "a", text: "Sign in" }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.provider.error && sh.provider.available && !sh.provider.refreshing)
                return [{ button: "a", text: qsTr("Retry") }, searchHint, refreshHint, { button: "start", text: "Browse by…" }]
            return [searchHint, refreshHint, { button: "start", text: "Browse by…" }]
        }
    }
}
