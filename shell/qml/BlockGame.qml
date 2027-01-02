import QtQuick
import Mudos

// A game's page where the theme is hard-edged, in one screen: its art with its
// name, facts, what it is and what can be done with it; under a line its achievements.
// `owner` is the GameDetailPage, which knows the game and its actions.
FocusScope {
    id: block
    property var owner
    readonly property var game: owner.game || ({})
    // The achievements keep their height and their place over the hints; the
    // art has the rest, and as many whole lines of the description as fit.
    readonly property real line: height - 368
    onActiveFocusChanged: if (activeFocus && !bar.activeFocus && !trophies.activeFocus) actions.forceActiveFocus()

    Rectangle { anchors.fill: parent; color: Theme.background }
    Item {
        y: bar.height
        width: parent.width
        height: block.line - y
        clip: true
        HeroArt { width: parent.width; height: block.line + 48; pictures: block.game.art || ({}) }
        Rectangle {   // dark at the left, for the words
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.94) }
                GradientStop { position: 0.36; color: Theme.fade(Theme.background, 0.76) }
                GradientStop { position: 0.56; color: Theme.fade(Theme.background, 0.6) }     // as far as the description reaches
                GradientStop { position: 0.76; color: Theme.fade(Theme.background, 0.14) }
                GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.04) }
            }
        }
    }
    Rectangle { y: block.line; width: parent.width; height: Theme.edge; color: Theme.rule }

    HeroTitle { id: name; x: 92; y: 128; lines: 2; width: parent.width - x - Theme.margin; text: block.game.title || "" }
    // A name that takes two lines has the room of two facts.
    readonly property bool longName: name.lineCount > 1
    Facts { id: facts; x: 92; y: Math.max(240, name.y + name.height + 16); width: 900; items: Format.gameFacts(block.game, true).filter(f => !block.longName || f.key !== "genre" && f.key !== "played") }
    Column {   // what to know first, if anything; then what it is
        id: about
        x: Theme.margin; y: 470
        width: 1000
        spacing: 8
        readonly property int lines: Math.max(3, Math.floor((actions.y - 12 - y - (notice.visible ? spacing : 0)) / 32))
        component Words: Text {
            width: about.width
            visible: text !== "" && maximumLineCount > 0
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: 32
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WordWrap
            elide: Text.ElideRight
        }
        Words { id: notice; text: block.owner.notice; color: block.game.unsupported ? Theme.bad : Theme.warn; maximumLineCount: about.lines }
        Words { text: block.owner.fullText; maximumLineCount: Math.max(1, about.lines - (notice.visible ? notice.lineCount : 0)); visible: text !== "" && notice.lineCount < about.lines }
    }
    ActionRow {
        id: actions
        y: block.line - 124
        width: parent.width
        focus: true
        settle: 600   // Install turns into Pause under the finger
        items: block.owner.settled ? block.owner.actionItems : block.owner.actionItems.slice(0, 1)
        Keys.onUpPressed: event => { if (!event.isAutoRepeat) bar.enter() }
        Keys.onDownPressed: { if (trophies.cards.length) { trophies.forceActiveFocus(); Sounds.play("move-shelf") } else Sounds.play("edge") }
    }

    Row {
        x: Theme.margin; y: block.line + 20
        spacing: 24
        opacity: below.opacity
        component Heading: Text {
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Theme.labelWeight
        }
        Heading { text: qsTr("Achievements") }
        Heading {
            readonly property var a: block.owner.achievements
            text: a && a.total > 0 ? qsTr("%1 of %2").arg(Format.number(a.unlocked)).arg(Format.number(a.total)) : ""
            color: Theme.textDim
        }
    }
    Item {
        id: below
        y: block.line + 72
        width: parent.width
        height: 172
        // Once it is known what there is (no pop-in).
        opacity: block.owner.achievementsIn || patience.done ? 1 : 0
        Timer { id: patience; property bool done: false; interval: 2000; running: true; onTriggered: done = true }
        ListView {
            id: trophies
            readonly property var cards: block.owner.achievementCards
            visible: cards.length > 0
            anchors.fill: parent
            orientation: ListView.Horizontal
            leftMargin: Theme.margin
            rightMargin: Theme.margin
            spacing: 28
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: Theme.margin
            preferredHighlightEnd: width - Theme.margin
            highlightMoveDuration: Theme.normal
            model: cards.length
            delegate: AchievementCard {
                required property int index
                entry: trophies.cards[index] || ({})
                selected: ListView.isCurrentItem && trophies.activeFocus
                onTapped: block.owner.openAchievements()
            }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Up) { actions.forceActiveFocus(); Sounds.play("move-shelf"); event.accepted = true }
                else if (event.key === Qt.Key_Down) event.accepted = true
                else if (Buttons.is(event, Buttons.a)) { block.owner.openAchievements(); event.accepted = true }
                else Sounds.step(trophies, event, "across")
            }
        }
        Rectangle {
            visible: !trophies.visible
            x: Theme.margin
            width: parent.width - 2 * x
            height: parent.height
            radius: Theme.radius
            color: Theme.surfaceHigh
            Icon { x: 34; anchors.verticalCenter: parent.verticalCenter; name: "trophy"; size: 30; color: Theme.textDim }
            Column {
                anchors { left: parent.left; leftMargin: 91; right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
                spacing: 12
                Text {
                    text: qsTr("No achievements")
                    color: Theme.text
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textBody
                    font.weight: Theme.labelWeight
                }
                Text {
                    width: parent.width
                    text: qsTr("%1 doesn't have any to unlock.").arg(block.game.title || "")
                    textFormat: Text.PlainText
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
            }
        }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
        hints: [{ button: "a", text: trophies.activeFocus ? qsTr("Open") : qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    }
    TopBar {
        id: bar
        width: parent.width
        area: "installed"
        onLeaving: actions.forceActiveFocus()
        onOpened: where => block.owner.shell.openArea(where)
        onPower: block.owner.shell.openPowerMenu()
        onDownloads: block.owner.shell.openDownloads()
    }
}
