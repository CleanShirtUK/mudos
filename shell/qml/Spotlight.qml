import QtQuick
import Mudos

// The one thing a front page leads with (the Store's headline offer, the
// Library's last game): its art across the page, its name, and its facts,
// each on its own line. Focusable; `chosen` when A is pressed on it.
Item {
    id: spotlight
    property var game: null              // { title, art, provider?, port? }
    property string kicker: ""
    property var facts: []               // Facts' items
    property bool waiting: false         // nothing yet: its empty shape
    readonly property bool selected: activeFocus
    signal chosen()

    height: 340

    Placeholder {
        anchors.fill: parent
        shape: "panel"
        visible: spotlight.waiting && !spotlight.game
    }
    Rounded {
        anchors.fill: parent
        radius: Theme.radiusLarge
        visible: !!spotlight.game
        Rectangle { anchors.fill: parent; color: Theme.surface }
        GameArt {
            anchors.fill: parent
            kind: "hero"
            readonly property var g: spotlight.game
            readonly property var a: (g && g.art) || ({})
            art: ({ cover: a.cover || "", landscape: a.wide || a.landscape || "", hero: a.hero || a.wide || "" })
            title: g ? g.title || "" : ""
            provider: !g ? "" : g.port ? "ports" : g.provider || "other"
        }
        Rectangle {   // the words sit on a shade, not on the art
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.fade(Theme.scrim, 0.9) }
                GradientStop { position: 0.45; color: Theme.fade(Theme.scrim, 0.55) }
                GradientStop { position: 0.75; color: "transparent" }
            }
        }
    }
    // the words: outside the rounded layer, on its shade
    Column {
        visible: !!spotlight.game
        anchors { left: parent.left; leftMargin: 40; verticalCenter: parent.verticalCenter }
        width: Math.min(1150, parent.width * 0.66)
        spacing: 8
        Text {
            id: kickerText
            text: spotlight.kicker
            color: Theme.accentText
            font.family: Theme.labelFont
            font.pixelSize: Theme.textSmall
            font.weight: Font.Bold
            font.capitalization: Font.AllUppercase
            font.letterSpacing: 2
        }
        Text {
            id: titleText
            width: parent.width
            text: spotlight.game ? spotlight.game.title || "" : ""
            textFormat: Text.PlainText
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Item { width: 1; height: 4; visible: spotlight.facts.length > 0 }
        Facts {
            width: parent.width
            items: spotlight.facts
            room: spotlight.height - 40 - kickerText.height - titleText.height - 28   // never past its edge
            ink: Qt.rgba(1, 1, 1, 0.92)
        }
    }
    FocusRing { anchors.fill: parent; radius: Theme.radiusLarge; visible: spotlight.selected }
    TapHandler { onTapped: { Ui.touchMode = true; spotlight.forceActiveFocus(); spotlight.chosen() } }
    Keys.onPressed: (event) => {
        if (spotlight.game && Buttons.is(event, Buttons.a)) { spotlight.chosen(); event.accepted = true }
    }
}
