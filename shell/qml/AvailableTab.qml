import QtQuick
import QtQuick.Effects
import Mudos

// Everything you own that is not on the console yet, ready to install: one
// shelf per provider, with its account state. Every shelf opens with a
// "View All" card before the games, and Refresh searches stores on demand.
FocusScope {
    id: tab
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property real footer: 0
    readonly property real side: footer > 0 ? 38 : Theme.margin
    readonly property var shelfList: { Backend.providers; return Sources.available() }
    readonly property bool anyRefreshing: Backend.providers.some(p => !!p.refreshing)

    function refreshAll() {
        Backend.call("library.refresh", {})
        if (tab.shell) tab.shell.toast("Refreshing your game stores…", "info")
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) {
            tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                shell: tab.shell, title: "Everything available", settingsKey: "available-all", view: "groups" })
            event.accepted = true
        } else if (event.key === Buttons.select) {
            refreshAll()
            event.accepted = true
        }
    }

    // Focusable Refresh button at the top of Available (Up from shelf 0 reaches it, or press Select anywhere)
    Item {
        id: topActions
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: tab.topInset }
        height: 64

        FocusScope {
            id: refreshBtn
            x: tab.footer > 0 ? 10 : Theme.margin
            width: Math.max(300, refreshRow.implicitWidth + 44)
            height: 52
            anchors.verticalCenter: parent.verticalCenter
            Rectangle {
                anchors.fill: parent
                radius: Theme.pill(height)
                color: refreshBtn.activeFocus ? Theme.surfaceHigh : Theme.surface
                border.color: refreshBtn.activeFocus ? Theme.accent : Theme.line
                border.width: refreshBtn.activeFocus ? Theme.focusWidth : 1
            }
            Row {
                id: refreshRow
                anchors.centerIn: parent
                spacing: 12
                Text {
                    text: tab.anyRefreshing ? "↻" : "⟳"
                    color: refreshBtn.activeFocus ? Theme.accent : Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.bold: true
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    text: tab.anyRefreshing ? "Refreshing stores…" : "Refresh stores"
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Keys.onPressed: (event) => {
                if (Buttons.is(event, Buttons.a)) { tab.refreshAll(); event.accepted = true }
                else if (event.key === Qt.Key_Down) { shelves.forceActiveFocus(); event.accepted = true }
            }
        }
    }

    ListView {
        id: shelves
        focus: true
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: shelvesFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        anchors {
            fill: parent
            topMargin: tab.topInset + 72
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
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 500
        highlightMoveDuration: Theme.normal
        bottomMargin: tab.footer > 0 ? 116 : 140
        cacheBuffer: 1600
        Keys.onUpPressed: (event) => {
            if (currentIndex <= 0) {
                refreshBtn.forceActiveFocus()
                event.accepted = true
            } else {
                decrementCurrentIndex()
                event.accepted = true
            }
        }

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            readonly property var provider: modelData.provider
            readonly property var platform: modelData.platform
            readonly property bool signedOut: provider.needsAccount && !provider.account
            readonly property bool onViewAll: row.visible && row.currentIndex === 0 && games.count > 0
            readonly property var focusGame: row.visible && row.currentIndex > 0 && games.count
                                             ? games.get(row.currentIndex - 1) : null
            width: shelves.width
            height: 64 + (signedOut || !provider.available || games.count === 0 ? 150 : 448)
            focus: ListView.isCurrentItem

            function openAll() {
                tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                    shell: tab.shell,
                    title: Sources.shelfName(shelf),
                    provider: shelf.provider.id,
                    platform: shelf.platform ? shelf.platform.id : ""
                })
            }

            GameFilter {
                id: games
                provider: shelf.provider.id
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
                    text: Sources.shelfName(shelf)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.platform ? shelf.provider.name + " · " + shelf.platform.games + " games"
                        : shelf.provider.id === "flatpak" ? "Free games from Flathub"
                        : !shelf.provider.available ? shelf.provider.reason
                        : (shelf.provider.account ? "Signed in as " + shelf.provider.account.name : "")
                          + (shelf.provider.account && (shelf.provider.refreshing || shelf.provider.error || games.count) ? " · " : "")
                          + (shelf.provider.refreshing ? "Updating…"
                             : shelf.provider.error ? "Could not update (" + shelf.provider.error + "), trying again soon"
                             : games.count ? games.count + (games.count === 1 ? " game" : " games") : "")
                    color: shelf.provider.error || !shelf.provider.available ? Theme.warn : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }

            // Signed out / unavailable: one clear action instead of an empty shelf.
            Rectangle {
                id: action
                visible: shelf.signedOut || !shelf.provider.available || games.count === 0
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
                        : shelf.provider.refreshing ? "Checking your library…"
                        : !shelf.provider.needsAccount ? "All of these are installed"
                        : "Everything you own here is installed"
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    elide: Text.ElideRight
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a) && shelf.signedOut && shelf.provider.available) {
                        tab.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: tab.shell, provider: shelf.provider })
                        event.accepted = true
                    }
                }
            }

            ListView {
                id: row
                visible: !action.visible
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
                    height: 360
                    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                    z: isSel ? 2 : 1

                    ViewAllCard {
                        anchors.fill: parent
                        visible: slot.isViewAll
                        title: "View All"
                        count: games.count
                        selected: slot.isSel
                    }
                    GameCard {
                        anchors.fill: parent
                        visible: !slot.isViewAll
                        game: slot.itemGame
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
                    } else if (event.key === Buttons.x) {
                        tab.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.y) {
                        shelf.openAll()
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
            if (refreshBtn.activeFocus)
                return [{ button: "a", text: "Refresh stores" }, { button: "start", text: "Browse by…" }]
            const sh = shelf, g = sh ? sh.focusGame : null, jobs = Backend.jobs
            if (sh && sh.onViewAll)
                return [{ button: "a", text: "View all" }, { button: "select", text: "Refresh" }, { button: "start", text: "Browse by…" }]
            if (g && g.id) {
                const list = [{ button: "a", text: "Open" }]
                if (!tab.shell.jobFor(g.id)) list.push({ button: "x", text: "Install" })
                list.push({ button: "y", text: "See all" }, { button: "select", text: "Refresh" }, { button: "start", text: "Browse by…" })
                return list
            }
            if (sh && sh.signedOut && sh.provider.available)
                return [{ button: "a", text: "Sign in" }, { button: "select", text: "Refresh" }, { button: "start", text: "Browse by…" }]
            return [{ button: "select", text: "Refresh" }, { button: "start", text: "Browse by…" }]
        }
    }
}
