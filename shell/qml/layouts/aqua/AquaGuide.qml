import QtQuick
import Mudos

// In a game: a dark see-through panel (the heads-up kind) with the game's
// name and gel buttons down it.
FocusScope {
    id: root
    property var shell
    property var askQuit: () => shell.quitGame()   // GuideMenu's question
    property var game: ({})
    property var frameGen: null
    onActiveFocusChanged: if (activeFocus) {
        list.currentIndex = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function nextMultiplier() { root.shell.nextMultiplier(frameGen, r => root.frameGen = r) }
    readonly property var items: [
        { text: "Resume", action: () => root.shell.resumeGame() },
        { text: "Quick settings", action: () => root.shell.openQuickSettings() },
        { text: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"), action: () => root.shell.cyclePerfOverlay() },
        { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
        root.shell && root.shell.achievementsLine() ? { text: "Achievements: " + root.shell.achievementsLine(), action: () => root.shell.openAchievements() } : null,
        root.frameGen ? { text: root.shell.frameGenText(root.frameGen), action: () => root.nextMultiplier() } : null,
        { text: qsTr("Controller type") + ": " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"), action: () => root.shell.cycleGamepadMode() },
        { text: "Quit game", danger: true, action: () => root.askQuit() },
    ].filter(x => x)
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) { root.items[list.currentIndex].action(); event.accepted = true }
    }

    Rectangle {
        id: hud
        x: 80; y: 80
        width: 660
        height: col.implicitHeight + 120
        radius: 14
        color: Qt.rgba(0.08, 0.08, 0.09, 0.82)
        border.color: Qt.rgba(1, 1, 1, 0.25)
        Rectangle {   // the close button of a heads-up panel
            x: 18; y: 16; width: 24; height: 24; radius: 12
            color: Qt.rgba(1, 1, 1, 0.2); border.color: Qt.rgba(1, 1, 1, 0.5)
            Text { anchors.centerIn: parent; text: "×"; color: "white"; font.pixelSize: 20 }
        }
        Text {
            anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 14 }
            text: "Now Playing"
            color: Qt.rgba(1, 1, 1, 0.8); font.family: Theme.font; font.pixelSize: Theme.textSmall; font.weight: Font.Bold
        }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 44; topMargin: 70 }
            spacing: 26
            Text {
                id: titleText
                width: parent.width
                maximumLineCount: 2
                elide: Text.ElideRight
                text: root.game.title || ""
                color: "white"; font.family: Theme.font; font.pixelSize: Theme.textTitle; font.weight: Font.Bold
                wrapMode: Text.WordWrap
            }
            ListView {
                id: list
                focus: true
                width: parent.width
                height: contentHeight
                // Counted, not the list itself: a row whose words change (the
                // overlay's "Changing…") must not send the selection to the top.
                model: 0
                readonly property int rows: root.items.length
                onRowsChanged: { const keep = Math.max(0, currentIndex); model = rows; currentIndex = Math.min(keep, rows - 1) }
                Component.onCompleted: { model = rows; currentIndex = 0 }
                interactive: false
                keyNavigationEnabled: true
                spacing: 10
                // Every button fits in the panel, never cut (FB-01).
                readonly property real rowH: Math.max(54, Math.min(70, Math.floor(
                    (root.height - 2 * hud.y - 120 - titleText.height - col.spacing - spacing * (count - 1)) / Math.max(1, count))))
                delegate: Item {
                    required property int index
                    readonly property var modelData: root.items[index] || ({ text: "" })
                    readonly property bool chosen: ListView.isCurrentItem
                    width: list.width; height: list.rowH
                    Gel { anchors.fill: parent; visible: parent.chosen; tint: parent.modelData.danger === true ? "#d23a3a" : Theme.accent; material: "gel" }
                    Text {
                        anchors { left: parent.left; leftMargin: 30; verticalCenter: parent.verticalCenter }
                        text: parent.modelData.text
                        color: "white"
                        font.family: Theme.font; font.pixelSize: Theme.textBody
                        font.weight: parent.chosen ? Font.Bold : Font.Normal
                        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.35)
                    }
                }
            }
        }
    }
}
