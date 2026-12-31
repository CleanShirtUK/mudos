import QtQuick
import QtQuick.Effects
import Mudos

// A game's achievements, from wherever it keeps them (Steam, Epic, GOG,
// RetroAchievements): how far along, then each one; the selected one in full
// beside the list.
SubPage {
    id: page
    property string gameId: ""
    property var info: null          // achievements.forGame
    property string show: "all"      // all, unlocked, locked
    readonly property var game: Backend.games.get(gameId)
    readonly property bool hasSubFrame: Theme.layout === "liquid" || Theme.layout === "blades"
    title: !hasSubFrame && game && game.title ? qsTr("Achievements, %1").arg(game.title) : qsTr("Achievements")
    subtitle: hasSubFrame && game && game.title ? game.title : ""

    function load(refresh) {
        Backend.call("achievements.forGame", { gameId: gameId, refresh: !!refresh }, (r, err) => {
            if (err) shell.toast(err, "bad")
            else page.info = r
        })
    }
    Component.onCompleted: load(false)
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "achievements.changed" && params.gameId === page.gameId)
                page.info = Object.assign({}, page.info || {}, params)
        }
    }

    readonly property var shown: {
        const items = (info && info.items) || []
        return show === "unlocked" ? items.filter(i => i.unlocked)
             : show === "locked" ? items.filter(i => !i.unlocked) : items
    }
    readonly property var selected: shown[list.currentIndex] || null
    function secret(a) { return a.hidden && !a.unlocked }
    function day(t) { return Format.date(new Date(t * 1000)) }

    hints: [{ button: "x", text: show === "all" ? qsTr("Unlocked only") : show === "unlocked" ? qsTr("Locked only") : qsTr("Show all") },
            { button: "y", text: qsTr("Check again") }, { button: "b", text: qsTr("Back") }]
    aside: selected ? {
        title: secret(selected) ? qsTr("Hidden achievement") : selected.name,
        about: secret(selected) ? qsTr("Keep playing to find out what it is.") : selected.description,
        facts: [{ label: qsTr("Status"), value: selected.unlocked ? (selected.unlockedAt ? qsTr("Unlocked %1").arg(day(selected.unlockedAt)) : qsTr("Unlocked"))
                                                            : qsTr("Locked"),
                  tone: selected.unlocked ? "good" : "" }]
               .concat(selected.rarity >= 0 ? [{ label: qsTr("Players who have it"), value: qsTr("%1%").arg(Format.number(selected.rarity, 1)) }] : [])
               .concat(selected.points ? [{ label: page.info.source === "epic" ? qsTr("XP") : qsTr("Points"), value: Format.number(selected.points) }] : []),
        note: page.info ? qsTr("From %1").arg(page.info.sourceName) : ""
    } : null
    asideMinHeight: area.height

    // The words sit `inset` in, so both panels end where the side panel does.
    readonly property int inset: Theme.bareWallpaper ? 16 : 0
    Backing { target: summary; padding: page.inset }
    Column {
        id: summary
        x: page.inset
        y: page.inset
        width: page.listWidth - 2 * page.inset
        spacing: 14
        visible: !!page.info
        Text {
            width: parent.width
            text: !page.info ? ""
                : page.info.signIn || page.info.error
                  || (page.info.total ? Format.spaced([qsTr("%1 of %2 unlocked").arg(Format.number(page.info.unlocked)).arg(Format.number(page.info.total)),
                                                         qsTr("%1%").arg(Format.number(Math.floor(100 * page.info.unlocked / page.info.total))),
                                                         page.info.points ? (page.info.source === "epic" ? qsTr("%1 XP").arg(Format.number(page.info.points)) : qsTr("%1 points").arg(Format.number(page.info.points))) : ""])
                                      : qsTr("This game has no achievements on %1.").arg(page.info.sourceName))
            color: page.info && (page.info.signIn || page.info.error) ? Theme.warn : Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
        }
        ProgressStrip {
            width: parent.width
            height: 10
            visible: !!page.info && page.info.total > 0
            value: page.info && page.info.total ? page.info.unlocked / page.info.total : 0
        }
    }

    Backing { target: list; padding: page.inset; targetHeight: Math.min(list.height, list.contentHeight) }
    ListView {
        id: list
        // Liquid: rows on one panel, the chosen one under a lens that flows (RowLens).
        readonly property bool flowing: Theme.gel.material === "liquid"
        highlightFollowsCurrentItem: !flowing
        highlight: flowing ? rowLens : null
        Component { id: rowLens; RowLens { view: list } }
        // The lens does not scroll the list: this keeps the chosen row in view.
        preferredHighlightBegin: height * 0.28
        preferredHighlightEnd: height * 0.72
        highlightRangeMode: ListView.ApplyRange
        highlightMoveDuration: Theme.fast
        x: page.inset
        y: (summary.visible ? summary.height + 2 * page.inset + 28 : 0) + page.inset
        width: page.listWidth - 2 * page.inset
        height: parent.height - y - page.inset
        focus: true
        clip: true
        layer.enabled: (list.contentY - list.originY > 2) || (list.contentHeight + list.originY - list.contentY > list.height + 2)
        layer.effect: MultiEffect {
            maskEnabled: true
            maskSource: listFade
            maskThresholdMin: 0.5
            maskSpreadAtMin: 1.0
        }
        spacing: 10
        MoreBelow { view: list; drop: 18 }
        keyNavigationEnabled: true
        model: page.shown
        Keys.onPressed: (event) => {
            Sounds.step(list, event, true)
            if (event.key === Buttons.x) {
                page.show = page.show === "all" ? "unlocked" : page.show === "unlocked" ? "locked" : "all"
                list.currentIndex = 0
                event.accepted = true
            } else if (event.key === Buttons.y) {
                page.load(true)
                shell.toast(qsTr("Checking %1…").arg(page.info ? page.info.sourceName : ""), "info")
                event.accepted = true
            }
        }
        delegate: Rectangle {
            required property var modelData
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            readonly property bool hiddenOne: page.secret(modelData)
            width: list.width
            height: 112
            radius: Theme.radius
            color: list.flowing ? "transparent" : current ? Theme.surfaceHigh : Theme.surface
            border.width: current && !list.flowing ? 3 : 0
            border.color: Theme.accent
            Rectangle {   // the icon (or a blank tile for a hidden one)
                id: tile
                anchors { left: parent.left; leftMargin: 20; verticalCenter: parent.verticalCenter }
                width: 80
                height: 80
                radius: Theme.radius / 2
                color: Theme.fade(Theme.text, 0.08)
                clip: true
                Image {
                    anchors.fill: parent
                    visible: !hiddenOne
                    source: modelData.unlocked ? modelData.icon : modelData.iconLocked
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                    cache: true
                    sourceSize: Qt.size(160, 160)
                    opacity: modelData.unlocked ? 1 : 0.5
                }
                Text {
                    anchors.centerIn: parent
                    visible: hiddenOne
                    text: "?"
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                }
            }
            Column {
                anchors { left: tile.right; leftMargin: 24; right: status.left; rightMargin: 20
                          verticalCenter: parent.verticalCenter }
                spacing: 6
                Text {
                    width: parent.width
                    text: hiddenOne ? qsTr("Hidden achievement") : modelData.name
                    color: modelData.unlocked ? Theme.text : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.weight: modelData.unlocked ? Font.DemiBold : Font.Normal
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    visible: text !== ""
                    text: hiddenOne ? "" : modelData.description
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
            }
            Text {
                id: status
                anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
                text: modelData.unlocked ? (modelData.unlockedAt ? "✓  " + Format.ago(modelData.unlockedAt) : "✓")
                    : modelData.rarity >= 0 ? qsTr("%1% have it").arg(Format.number(modelData.rarity, 1)) : ""
                color: modelData.unlocked ? Theme.good : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }
    }
    EdgeFade {
        id: listFade
        target: list
        topFadeHeight: list.contentY - list.originY > 2 ? 36 : 0
        fadeHeight: list.contentHeight + list.originY - list.contentY > list.height + 2 ? 48 : 0
    }
    // Until the achievements come: SubPage's empty rows and panel (no pop-in).
    loading: !page.info
}
