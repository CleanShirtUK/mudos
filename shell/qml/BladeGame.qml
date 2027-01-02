import QtQuick
import Mudos

// Blades: a game's page, on the blade it was opened from. What can be done with it down the left, as on any
// blade, and beside it the game: its picture in a frame, its facts, what it is,
// and the first of its achievements. `owner` is the GameDetailPage, which
// knows the game and its actions.
FocusScope {
    id: page
    property var owner
    readonly property var game: owner.game || ({})
    readonly property real col: 500
    onActiveFocusChanged: if (activeFocus && !trophies.activeFocus) actions.forceActiveFocus()

    Backdrop { anchors.fill: parent }
    Text {
        x: 60; y: Theme.barHeight - 18 - height
        width: parent.width - x - 380
        TextMetrics { id: oneLine; font.family: Theme.headingFont; font.pixelSize: Theme.textLarge; text: page.game.title || "" }
        readonly property bool long_: oneLine.width > width       // two lines, a size down
        text: page.game.title || ""
        textFormat: Text.PlainText
        color: Theme.barText
        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.4)
        font.family: Theme.headingFont
        font.pixelSize: long_ ? Theme.textBody : Theme.textLarge
        wrapMode: long_ ? Text.WordWrap : Text.NoWrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    FocusScope {
        id: pane
        readonly property bool growsLists: true
        readonly property real footRoom: 0
        property var menu: null
        focus: true
        x: 36; y: Theme.barHeight + 24
        width: page.col
        height: parent.height - y - Theme.footHeight - 12
        MenuList {
            id: actions
            anchors.fill: parent
            focus: true
            settle: 600   // Install turns into Pause under the finger
            grooved: true
            items: (page.owner.settled ? page.owner.actionItems : page.owner.actionItems.slice(0, 1)).map(i => Object.assign({ drawn: true, opens: false, icon: "more" }, i))
            Keys.priority: Keys.BeforeItem
            Keys.onRightPressed: event => { if (trophies.count) { Sounds.play("move"); trophies.forceActiveFocus() } else if (page.owner.achievementsIn) event.accepted = false; else Sounds.play("edge") }
        }
    }
    BladeGroove {
        readonly property var row: actions.currentItem
        x: pane.x; y: pane.y
        z: 1
        width: pane.width + 18; height: pane.height
        open: actions.activeFocus && !!row
        from: row ? row.y - actions.contentY - 2 : 0
        to: row ? from + row.height + 4 : 0
    }

    Item {
        id: about
        x: pane.x + pane.width + 48; y: pane.y
        width: parent.width - x - 36
        height: pane.height
        Rectangle {
            id: frame
            width: 440; height: 256
            radius: Theme.radius
            color: Qt.rgba(1, 1, 1, 0.5)
            border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.45)
            GamePicture { anchors { fill: parent; margins: 9 } game: page.game }
        }
        Facts { x: frame.width + 28; y: 2; width: parent.width - x; room: frame.height; items: Format.gameFacts(page.game, true) }
        component Words: Text {
            width: about.width
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: 1.14
            wrapMode: Text.WordWrap
            elide: Text.ElideRight
        }
        Column {   // what to know first, if anything; then what it is
            id: told
            y: frame.height + 22
            width: parent.width
            spacing: 8
            Words { id: notice; visible: text !== ""; text: page.owner.notice; color: page.game.unsupported ? Theme.bad : Theme.warn; font.weight: Font.Bold; maximumLineCount: 2 }
            Words {
                visible: text !== ""; text: page.owner.fullText
                lineHeight: 33; lineHeightMode: Text.FixedHeight
                readonly property real room: (page.owner.achievementsIn && !trophies.count ? about.height : caption.y - 20) - told.y - (notice.visible ? notice.height + told.spacing : 0)
                maximumLineCount: Math.max(1, Math.floor(room / 33))
            }
        }
        Rectangle {   // across the top of its achievements
            id: caption
            opacity: below.opacity
            visible: trophies.count > 0
            y: below.y - 62
            width: parent.width; height: 50
            radius: 6
            color: Qt.rgba(0, 0, 0, 0.13)
            Text {
                x: 20; anchors.verticalCenter: parent.verticalCenter
                width: parent.width - count.width - 60
                readonly property var on: trophies.activeFocus ? page.owner.achievementCards[trophies.currentIndex] : null
                text: !on ? qsTr("Achievements") : on.hidden && !on.unlocked ? qsTr("Hidden achievement") : on.name || ""
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textBody
                elide: Text.ElideRight
            }
            Text {
                id: count
                anchors { right: parent.right; rightMargin: 20; verticalCenter: parent.verticalCenter }
                readonly property var a: page.owner.achievements
                text: a && a.total > 0 ? qsTr("%1 of %2").arg(Format.number(a.unlocked)).arg(Format.number(a.total)) : ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall + 2
            }
        }
        Item {
            id: below
            y: parent.height - height
            width: parent.width; height: 112
            // Once it is known what there is (no pop-in).
            opacity: page.owner.achievementsIn || patience.done ? 1 : 0
            Timer { id: patience; property bool done: false; interval: 2000; running: true; onTriggered: done = true }
            ListView {
                id: trophies
                anchors.fill: parent
                orientation: ListView.Horizontal
                interactive: false
                spacing: Math.floor((width - 7 * 112) / 6)
                model: Math.min(7, page.owner.achievementCards.length)
                delegate: BladeTile {
                    required property int index
                    width: 112; height: 112
                    entry: page.owner.achievementCards[index] || ({})
                    selected: ListView.isCurrentItem && trophies.activeFocus
                    onTapped: page.owner.openAchievements()
                }
                Keys.onPressed: (event) => {
                    if (event.key === Qt.Key_Left && currentIndex <= 0 || Buttons.is(event, Buttons.b)) { Sounds.play("back"); actions.forceActiveFocus(); event.accepted = true }
                    else if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) event.accepted = true
                    else if (Buttons.is(event, Buttons.a)) { Sounds.play("confirm"); page.owner.openAchievements(); event.accepted = true }
                    else Sounds.step(trophies, event, "across")
                }
            }
        }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom }
        hints: [{ button: "a", text: trophies.activeFocus ? qsTr("Open") : qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    }
    TopBar { width: parent.width; area: "installed" }
}
