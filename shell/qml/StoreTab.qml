import QtQuick
import Mudos

// One shelf per provider: games you can get (owned but not installed, or free),
// plus the provider's account state. Every provider gets the same treatment.
// A ROM library (RomM) spans many systems: it gets one shelf per system.
FocusScope {
    id: tab
    property var shell
    readonly property var shelfList: {
        const list = []
        for (const p of Backend.providers) {
            const perSystem = p.id === "romm" && p.account && (p.platforms || []).length
            if (!perSystem) { list.push({ provider: p, platform: null, first: true }); continue }
            p.platforms.forEach((pl, i) => list.push({ provider: p, platform: pl, first: i === 0 }))
        }
        return list
    }

    ListView {
        id: shelves
        focus: true
        anchors { fill: parent; topMargin: 150 }
        model: tab.shelfList
        spacing: 36
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 520
        highlightMoveDuration: Theme.normal
        bottomMargin: 160
        cacheBuffer: 1600

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            readonly property var provider: modelData.provider
            readonly property var platform: modelData.platform
            readonly property bool signedOut: provider.needsAccount && !provider.account
            width: shelves.width
            height: 64 + (signedOut || !provider.available || games.count === 0 ? 150 : 400)
            focus: ListView.isCurrentItem

            GameFilter {
                id: games
                provider: shelf.provider.id
                platform: shelf.platform ? shelf.platform.id : ""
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
                    text: shelf.platform ? shelf.platform.name : shelf.provider.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.platform ? shelf.provider.name + " · " + shelf.platform.games + " games"
                        : !shelf.provider.available ? shelf.provider.reason
                        : shelf.provider.account ? "Signed in as " + shelf.provider.account.name
                        : shelf.provider.refreshing ? "Updating…"
                        : shelf.provider.error ? shelf.provider.error
                        : ""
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
                height: 380
                orientation: ListView.Horizontal
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                spacing: Theme.gap
                model: games
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin - 264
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
                    } else if (event.key === Buttons.y) {
                        tab.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.x) {
                        tab.shell.push(Qt.resolvedUrl("StoreBrowsePage.qml"), {
                            shell: tab.shell, title: shelf.platform ? shelf.platform.name : shelf.provider.name,
                            provider: shelf.provider.id, platform: shelf.platform ? shelf.platform.id : "" })
                        event.accepted = true
                    }
                }
            }
        }
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Open" }, { button: "y", text: "Install" }, { button: "x", text: "See all" }]
    }
}
