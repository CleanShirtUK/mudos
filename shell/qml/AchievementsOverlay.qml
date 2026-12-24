import QtQuick
import Mudos

// The running game's achievements inside the guide (F14), beside Friends and
// Quick Settings, so the player looks them up without leaving the game:
// how far along, then each one (all / unlocked / locked), the selected one
// with its full description and how rare it is.
FocusScope {
    id: root
    property var shell
    property string gameId: ""
    property var info: null          // achievements.forGame
    property string show: "all"      // all, unlocked, locked
    readonly property bool blade: Theme.layout === "blades"
    readonly property color mainText: blade ? "#1a2024" : Theme.text
    readonly property color secondaryText: blade ? "#444b51" : Theme.textDim
    signal closed()

    function reset() {
        show = "all"
        at = 0
        first = 0
        load(false)
        Qt.callLater(() => root.forceActiveFocus())
    }
    function load(refresh) {
        if (!gameId) return
        Backend.call("achievements.forGame", { gameId: gameId, refresh: !!refresh }, (r, err) => {
            root.info = err ? { error: qsTr("Could not get the achievements. Press Y to try again.") } : r
            console.info("guide: achievements for", gameId + ":", err ? err : r.unlocked + " of " + r.total)
        })
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "achievements.changed" && params.gameId === root.gameId)
                root.info = Object.assign({}, root.info || {}, params)
        }
    }

    readonly property var shown: {
        const items = (info && info.items) || []
        return show === "unlocked" ? items.filter(i => i.unlocked)
             : show === "locked" ? items.filter(i => !i.unlocked) : items
    }
    function secret(a) { return a.hidden && !a.unlocked }

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (Buttons.is(event, Buttons.b)) { root.closed(); event.accepted = true }
        else if (event.key === Buttons.x) {
            show = show === "all" ? "unlocked" : show === "unlocked" ? "locked" : "all"
            root.at = 0; root.first = 0
            console.info("guide: achievements showing", show + ":", shown.length)
            event.accepted = true
        } else if (event.key === Buttons.y) { load(true); event.accepted = true }
        else if (event.key === Qt.Key_Down && at < shown.length - 1) { at++; event.accepted = true }
        else if (event.key === Qt.Key_Up && at > 0) { at--; event.accepted = true }
    }
    // Only whole rows are ever shown (B17): the list starts at row `first`
    // and ends at the last row that fits whole; it moves a row at a time to
    // keep the selected one (opened to its whole description) in view.
    property int at: 0
    property int first: 0
    onAtChanged: Qt.callLater(reveal)
    onShownChanged: { at = Math.min(at, Math.max(0, shown.length - 1)); first = Math.min(first, at); Qt.callLater(reveal) }
    function rowAt(i) { return rowsRepeater.itemAt(i) }
    function bottomOf(i) { const r = rowAt(i), f = rowAt(first); return r && f ? r.y + r.height - f.y : 0 }
    function reveal() {
        if (at < first) first = at
        while (first < at && bottomOf(at) > viewport.height) first++
    }
    // Rows from `first` that fit whole: the visible height ends after the last.
    readonly property real wholeHeight: {
        rowsColumn.height; first; viewport.height
        let h = 0
        for (let i = first; i < shown.length; i++) {
            const b = bottomOf(i)
            if (!rowAt(i) || b > viewport.height) break
            h = b
        }
        return h
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }

    PanelSurface {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: root.blade ? 0 : 24 }
        width: root.blade ? Math.round(parent.width * 0.47) : 900
        bladeForm: "guide"
        bladeLabel: "Achievements"
        bladeHeader: 160
        readonly property int inset: root.blade ? 72 : 44

        Column {
            id: header
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.inset; topMargin: 32
                      rightMargin: root.blade ? panel.bladeRightInset : panel.inset }
            spacing: 10
            Text {
                width: parent.width
                text: "Achievements"
                color: root.blade ? "white" : Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                readonly property string title: (Backend.games.get(root.gameId) || {}).title || ""
                text: !root.info ? title
                    : root.info.signIn || root.info.error
                      || (root.info.total ? root.info.unlocked + " of " + root.info.total + " unlocked"
                                          : "This game has no achievements.")
                color: root.blade ? "white" : root.info && (root.info.signIn || root.info.error) ? Theme.warn : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
            ProgressStrip {
                width: parent.width
                height: 8
                visible: !!root.info && root.info.total > 0
                value: root.info && root.info.total ? root.info.unlocked / root.info.total : 0
            }
        }

        Item {
            id: viewport
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: hints.top
                      leftMargin: panel.inset; rightMargin: root.blade ? panel.bladeRightInset : panel.inset
                      topMargin: 24; bottomMargin: 20 }
        Item {
            id: list
            width: parent.width
            height: root.wholeHeight
            clip: true
            Column {
            id: rowsColumn
            width: parent.width
            spacing: 8
            y: root.rowAt(root.first) ? -root.rowAt(root.first).y : 0
            Behavior on y { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
            Repeater {
            id: rowsRepeater
            model: root.shown
            delegate: Rectangle {
                required property var modelData
                required property int index
                readonly property bool current: index === root.at
                readonly property bool hiddenOne: root.secret(modelData)
                width: list.width
                // The selected one opens up to its whole description.
                height: Math.max(88, words.implicitHeight + 32)
                radius: root.blade ? 4 : Theme.radius
                color: root.blade ? (current ? "#e9ffffff" : "#28ffffff") : current ? Theme.surfaceHigh : Theme.surface
                border.width: current && !root.blade ? 3 : 0
                border.color: Theme.accent
                Rectangle {
                    id: tile
                    anchors { left: parent.left; leftMargin: 16; top: parent.top; topMargin: 12 }
                    width: 64; height: 64
                    radius: Theme.radius / 2
                    color: Theme.fade(Theme.text, 0.08)
                    clip: true
                    Image {
                        anchors.fill: parent
                        visible: !hiddenOne
                        source: modelData.unlocked ? (modelData.icon || "") : (modelData.iconLocked || modelData.icon || "")
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        sourceSize: Qt.size(128, 128)
                        opacity: modelData.unlocked ? 1 : 0.5
                    }
                    Text {
                        anchors.centerIn: parent
                        visible: hiddenOne
                        text: "?"
                        color: root.secondaryText
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                    }
                }
                Column {
                    id: words
                    anchors { left: tile.right; leftMargin: 18; right: status.left; rightMargin: 16; top: parent.top; topMargin: 16 }
                    spacing: 4
                    Text {
                        width: parent.width
                        text: hiddenOne ? "Hidden achievement" : modelData.name
                        color: modelData.unlocked ? root.mainText : root.secondaryText
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody - 2
                        font.weight: modelData.unlocked ? Font.DemiBold : Font.Normal
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                    Text {
                        width: parent.width + 16 + status.width   // the status is only beside the name
                        visible: text !== ""
                        text: hiddenOne ? (current ? "Keep playing to find out what it is." : "") : (modelData.description || "")
                        color: root.secondaryText
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall - 2
                        wrapMode: current ? Text.WordWrap : Text.NoWrap
                        elide: current ? Text.ElideNone : Text.ElideRight
                    }
                }
                Text {
                    id: status
                    anchors { right: parent.right; rightMargin: 20; top: parent.top; topMargin: 18 }
                    text: modelData.unlocked ? (modelData.unlockedAt ? "✓  " + Format.ago(modelData.unlockedAt) : "✓")
                        : modelData.rarity >= 0 ? qsTr("%1% have it").arg(Format.number(modelData.rarity, 1)) : qsTr("Locked")
                    color: modelData.unlocked ? (root.blade ? "#275a23" : Theme.good) : root.secondaryText
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 2
                }
            }
            }
            }
        }
        }
        Text {
            visible: !root.info
            anchors.centerIn: viewport
            text: "Looking up achievements…"
            color: root.secondaryText
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }

        HintBar {
            id: hints
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: panel.inset; bottomMargin: root.blade ? 33 : 44 }
            pill: !root.blade
            hints: [{ button: "x", text: root.show === "all" ? "Unlocked only" : root.show === "unlocked" ? "Locked only" : "Show all" },
                    { button: "y", text: "Check again" }, { button: "b", text: "Back to Guide" }]
        }
    }
}
