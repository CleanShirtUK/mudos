import QtQuick
import QtQuick.Effects
import Mudos

// Everything you own that is not on the console yet, ready to install: one
// shelf per provider, with its account state. Every provider gets the same
// treatment. A ROM library (RomM) spans many systems: one shelf per system.
// Ports get one shelf per kind; a recompilation whose base ROM is nowhere to
// be found is greyed out and says what is missing.
FocusScope {
    id: tab
    property var shell
    property real topInset: 150      // room for the layout's own bar
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops above it and the hints sit in it, with no fade.
    property real footer: 0
    readonly property var shelfList: { Backend.providers; return Sources.available() }

    // Start: everything to install at once, in rows by platform, genre, series...
    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) {
            tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                shell: tab.shell, title: "Everything available", settingsKey: "available-all", view: "groups" })
            event.accepted = true
        } else if (event.key === Buttons.select) {   // View: every store's shop at once
            tab.shell.push(Qt.resolvedUrl("StorePage.qml"), { shell: tab.shell })
            event.accepted = true
        }
    }

    ListView {
        id: shelves
        focus: true
        // Dissolves under the button hints instead of running behind them.
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: shelvesFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        anchors { fill: parent; topMargin: tab.topInset; bottomMargin: tab.footer > 0 ? tab.footer + 8 : 0 }
        model: tab.shelfList
        spacing: 36
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 520
        highlightMoveDuration: Theme.normal
        bottomMargin: tab.footer > 0 ? 30 : 160
        cacheBuffer: 1600

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            readonly property var provider: modelData.provider
            readonly property var platform: modelData.platform
            readonly property string kind: modelData.kind || ""
            readonly property bool signedOut: provider.needsAccount && !provider.account
            // What the shelf's focus is on, for the hints: a game, or its one action.
            readonly property var focusGame: row.visible && row.currentIndex >= 0 && games.count
                                             ? games.get(row.currentIndex) : null
            width: shelves.width
            height: 64 + (signedOut || !provider.available || games.count === 0 ? 150 : 430)
            focus: ListView.isCurrentItem

            GameFilter {
                id: games
                provider: shelf.provider.id
                platform: shelf.platform ? shelf.platform.id : ""
                kind: shelf.kind
                notInstalledOnly: true
                onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
            }

            Row {
                id: header
                x: Theme.margin
                spacing: 20
                height: 56
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.platform ? shelf.platform.name : shelf.kind ? Format.kindName(shelf.kind) : shelf.provider.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.platform ? shelf.provider.name + " · " + shelf.platform.games + " games"
                        : shelf.kind === "recomp" ? "Native PC versions built from the original game: base ROMs come from RomM"
                        : shelf.kind === "port" ? "Rebuilt for PC from the original game: base ROMs come from RomM"
                        : shelf.kind === "game" ? "Free and open-source games"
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
                x: Theme.margin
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
                        : shelf.kind ? "All of these are installed"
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
                height: 410
                orientation: ListView.Horizontal
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                spacing: Theme.gap
                model: games
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin - 240
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: GameCard {
                    required property var model
                    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                    game: model.game
                    readonly property var job: tab.shell.jobFor(model.game.id)
                    progress: job ? job.progress : -2
                    selected: ListView.isCurrentItem && row.activeFocus
                }
                Keys.onPressed: (event) => {
                    const g = games.get(currentIndex)
                    if (!g.id) return
                    if (Buttons.is(event, Buttons.a)) {
                        tab.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: tab.shell, gameId: g.id })
                        event.accepted = true
                    } else if (event.key === Buttons.x) {   // a game's second action, as in the browse page
                        if (g.blocked) tab.shell.toast(g.blocked, "warn")
                        else tab.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.y) {
                        tab.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                            shell: tab.shell,
                            title: shelf.platform ? shelf.platform.name : shelf.kind ? Format.kindName(shelf.kind) : shelf.provider.name,
                            provider: shelf.provider.id, platform: shelf.platform ? shelf.platform.id : "", kind: shelf.kind })
                        event.accepted = true
                    }
                }
            }
        }
    }

    EdgeFade { id: shelvesFade; target: shelves; fadeHeight: tab.footer > 0 ? 40 : 240 }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 56 }
        readonly property var shelf: shelves.currentItem
        hints: {
            const sh = shelf, g = sh ? sh.focusGame : null, jobs = Backend.jobs   // re-evaluates as downloads start
            if (g && g.id) {
                const list = [{ button: "a", text: "Open" }]
                if (!g.blocked && !tab.shell.jobFor(g.id)) list.push({ button: "x", text: "Install" })
                list.push({ button: "y", text: "See all" }, { button: "start", text: "Browse by…" }, { button: "select", text: "Store" })
                return list
            }
            if (sh && sh.signedOut && sh.provider.available)
                return [{ button: "a", text: "Sign in" }, { button: "start", text: "Browse by…" }, { button: "select", text: "Store" }]
            return [{ button: "start", text: "Browse by…" }, { button: "select", text: "Store" }]
        }
    }
}
