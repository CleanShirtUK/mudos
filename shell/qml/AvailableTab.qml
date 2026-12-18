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
    function loadReadyPorts() {
        if (portsLoading) return
        portsLoading = true
        Backend.call("ports.ready", {}, (r, err) => {
            tab.portsLoading = false
            tab.portsUnavailable = !!err
            if (!err) tab.readyPorts = r || []
        })
    }
    Component.onCompleted: loadReadyPorts()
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

    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) {
            tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                shell: tab.shell, title: "Everything available", settingsKey: "available-all", view: "groups" })
            event.accepted = true
        } else if (event.key === Buttons.x) {
            refreshAll()
            event.accepted = true
        }
    }

    ListView {
        id: shelves
        focus: true
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: shelvesFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        anchors {
            fill: parent
            topMargin: tab.topInset
            leftMargin: tab.footer > 0 ? -28 : 0
            rightMargin: tab.footer > 0 ? -28 : 0
            bottomMargin: tab.footer > 0 ? tab.footer + 4 : 0
        }
        model: tab.shelfList
        spacing: 32
        topMargin: 8
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        // below the intro line, so it stays in view on the first shelf
        preferredHighlightBegin: headerItem ? headerItem.height : 0
        preferredHighlightEnd: height - 500
        highlightMoveDuration: Theme.normal
        bottomMargin: tab.footer > 0 ? 116 : 140
        cacheBuffer: 1600
        // What this space is, next to Library (installed) and Store (new games).
        header: Text {
            x: tab.side
            width: shelves.width - 2 * tab.side
            height: visible ? implicitHeight + 20 : 0
            visible: tab.portsUnavailable || tab.portsLoading
            text: tab.portsLoading ? qsTr("Checking native versions…") : qsTr("Native ports unavailable. Press X to retry.")
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            // The native-versions shelf: store cards, no provider.
            readonly property bool portsShelf: !!modelData.ports
            readonly property var provider: modelData.provider || tab.noProvider
            readonly property var platform: modelData.platform || null
            readonly property bool signedOut: provider.needsAccount && !provider.account
            readonly property bool onViewAll: row.visible && row.currentIndex === 0 && games.count > 0
            readonly property var focusGame: row.visible && row.currentIndex > 0 && games.count
                                             ? games.get(row.currentIndex - 1) : null
            // The native versions row starts with View All too (index 0): every
            // native version, not only those ready for games at hand.
            readonly property bool onPortsAll: portsShelf && portRow.currentIndex === 0
            readonly property var focusPort: portsShelf && portRow.currentIndex > 0 ? tab.readyPorts[portRow.currentIndex - 1] : null
            width: shelves.width
            height: 64 + (portsShelf ? 448 : signedOut || !provider.available || games.count === 0 ? 150 : 448)
            focus: ListView.isCurrentItem

            function openAll() {
                if (shelf.portsShelf) {
                    tab.shell.push(Qt.resolvedUrl("PortsBrowsePage.qml"), { shell: tab.shell })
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

            Row {
                id: header
                x: tab.side
                spacing: 20
                height: 56
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.portsShelf ? "Native versions of games you own" : Sources.shelfName(shelf)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.portsShelf ? "Often sharper and smoother. One press installs it, and the game too if needed"
                        : shelf.platform ? shelf.provider.name + " · " + shelf.platform.games + " games"
                        : shelf.provider.id === "flatpak" ? "Free games from Flathub"
                        : !shelf.provider.available ? shelf.provider.reason
                        : (shelf.provider.account ? "Signed in as " + shelf.provider.account.name : "")
                          + (shelf.provider.account && (shelf.provider.refreshing || shelf.provider.error || games.count) ? " · " : "")
                          + (shelf.provider.refreshing ? "Updating…"
                             : shelf.provider.error ? qsTr("Could not update: %1").arg(shelf.provider.error)
                             : games.count ? games.count + (games.count === 1 ? " game" : " games") : "")
                    color: shelf.provider.error || !shelf.provider.available ? Theme.warn : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }

            // Signed out / unavailable: one clear action instead of an empty shelf.
            Rectangle {
                id: action
                visible: !shelf.portsShelf && (shelf.signedOut || !shelf.provider.available || games.count === 0)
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
                        : !shelf.provider.needsAccount ? "All of these are installed"
                        : "Everything you own here is installed"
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
                visible: !action.visible && !shelf.portsShelf
                focus: visible
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: 432
                orientation: ListView.Horizontal
                clip: true
                layer.enabled: visible && (!atXBeginning || !atXEnd)
                layer.effect: MultiEffect { maskEnabled: true; maskSource: rowFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
                leftMargin: tab.side
                rightMargin: tab.side
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                // Index 0 is the "View All" card; indices 1..count are the games.
                model: games.count > 0 ? games.count + 1 : 0
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: tab.side
                preferredHighlightEnd: width - tab.side - 240
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: Item {
                    id: slot
                    required property int index
                    readonly property bool isViewAll: index === 0
                    readonly property var itemGame: { games.revision; return index > 0 ? games.get(index - 1) : ({}) }
                    readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
                    width: 240
                    height: row.height
                    z: isSel ? 2 : 1

                    ViewAllCard {
                        anchors.verticalCenter: parent.verticalCenter
                        visible: slot.isViewAll
                        title: "View All"
                        count: games.count
                        selected: slot.isSel
                    }
                    GameCard {
                        anchors.verticalCenter: parent.verticalCenter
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
                        if (Buttons.is(event, Buttons.a) || event.key === Buttons.y) {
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
                    } else if (event.key === Buttons.y) {
                        shelf.openAll()
                        event.accepted = true
                    }
                }
            }
            ListView {
                id: portRow
                visible: shelf.portsShelf
                focus: visible
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: 432
                orientation: ListView.Horizontal
                clip: true
                leftMargin: tab.side
                rightMargin: tab.side
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                model: shelf.portsShelf ? tab.readyPorts.length + 1 : 0
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: tab.side
                preferredHighlightEnd: width - tab.side - 240
                highlightMoveDuration: Theme.normal
                delegate: Item {
                    id: pslot
                    required property int index
                    readonly property bool isViewAll: index === 0
                    readonly property var port: index > 0 ? tab.readyPorts[index - 1] : null
                    readonly property bool isSel: ListView.isCurrentItem && portRow.activeFocus
                    width: 240
                    height: portRow.height
                    z: isSel ? 2 : 1
                    ViewAllCard {
                        anchors.verticalCenter: parent.verticalCenter
                        visible: pslot.isViewAll
                        title: "View All"
                        count: tab.readyPorts.length
                        selected: pslot.isSel
                    }
                    StoreCard {
                        anchors.verticalCenter: parent.verticalCenter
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
                    if ((Buttons.is(event, Buttons.a) && shelf.onPortsAll) || event.key === Buttons.y) {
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

    EdgeFade {
        id: shelvesFade
        target: shelves
        topFadeHeight: shelves.contentY > shelves.originY + shelves.topMargin + 4 ? 72 : 0
        fadeHeight: shelves.atYEnd ? 0 : (tab.footer > 0 ? 115 : 140)
    }

    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        readonly property var shelf: shelves.currentItem
        hints: {
            const sh = shelf, g = sh ? sh.focusGame : null
            const refreshHint = { button: "x", text: tab.anyRefreshing ? "Refreshing…" : "Refresh" }
            if (sh && sh.onPortsAll)
                return [{ button: "a", text: "View all" }, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.portsShelf)
                return [{ button: "a", text: "Open" }, refreshHint, { button: "y", text: "See all" }, { button: "start", text: "Browse by…" }]
            if (sh && sh.onViewAll)
                return [{ button: "a", text: "View all" }, refreshHint, { button: "start", text: "Browse by…" }]
            if (g && g.id)
                return [{ button: "a", text: "Open" }, refreshHint, { button: "y", text: "See all" }, { button: "start", text: "Browse by…" }]
            if (sh && sh.signedOut && sh.provider.available)
                return [{ button: "a", text: "Sign in" }, refreshHint, { button: "start", text: "Browse by…" }]
            if (sh && sh.provider.error && sh.provider.available && !sh.provider.refreshing)
                return [{ button: "a", text: qsTr("Retry") }, refreshHint, { button: "start", text: "Browse by…" }]
            return [refreshHint, { button: "start", text: "Browse by…" }]
        }
    }
}
