import QtQuick
import Mudos

// Shown between "Play" and the game's first window (and briefly while closing),
// with live progress stages (save sync, Proton prefix, shader compilation).
Rectangle {
    id: root
    property var game: ({})
    property string mode: "starting"     // "starting" | "stopping"
    property string stage: ""
    property string detail: ""
    color: Theme.background
    // Not in Liquid: its glass takes a picture of the whole screen as it opens,
    // in the first frame after Play, and the art then hides it (W2).
    Loader { anchors.fill: parent; active: !art.liquid; sourceComponent: Component { PanelSurface {} } }
    // Liquid: it fades up over Home rather than cutting to it.
    opacity: Math.min(1, enter * 3)

    // Liquid: starting, the art settles in from a push and keeps drifting
    // closer, the words rising after it; closing, it pulls back. Each stage
    // rolls in over the last. Otherwise it is simply there.
    property bool sounds: true   // one of the two covers (home, overlay) plays them
    property real enter: 1
    property real drift: 0
    onVisibleChanged: {
        if (!visible) { entering.stop(); drifting.stop(); enter = 1; drift = 0; return }
        if (sounds) Sounds.play(mode === "stopping" ? "return" : "launch")
        if (!Motion.full) return
        // From part way: the first frame after the press shows it already,
        // however late that frame is.
        enter = 0.15; drift = 0
        entering.restart(); drifting.restart()
    }
    NumberAnimation { id: entering; target: root; property: "enter"; to: 1; duration: Motion.ms(760); easing.type: Easing.OutCubic }
    NumberAnimation { id: drifting; target: root; property: "drift"; to: 1; duration: Motion.ms(30000); easing.type: Easing.OutSine }
    readonly property real artScale: (mode === "stopping" ? 1.04 - 0.04 * (1 - enter) : 1 + 0.1 * (1 - enter)) + 0.06 * drift

    GameArt {
        id: art
        // Liquid: whole and shaded, never see-through to the glass under it.
        readonly property bool liquid: Theme.surfaceStyle.material === "liquid"
        anchors.fill: parent
        art: root.game.art || {}
        title: ""
        provider: root.game.provider || ""
        kind: "hero"
        opacity: (liquid ? 1 : 0.35) * Math.min(1, root.enter * 2)
        scale: root.artScale
    }
    Rectangle {
        anchors.fill: parent
        visible: art.liquid
        color: Theme.fade(Theme.background, 0.65)
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.25) }
            GradientStop { position: 0.55; color: Qt.rgba(0, 0, 0, 0.55) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.90) }
        }
    }
    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 132 }
        spacing: 20
        opacity: Math.max(0, root.enter * 1.4 - 0.4)
        transform: Translate { y: 60 * (1 - root.enter) }
        Text {
            width: parent.width
            text: root.game.title || ""
            textFormat: Text.PlainText
            color: "white"
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.textLarge
            elide: Text.ElideRight
        }
        Row {
            spacing: 24
            BusyDots { anchors.verticalCenter: parent.verticalCenter }
            Column {
                id: words
                spacing: 6
                anchors.verticalCenter: parent.verticalCenter
                // A new stage rolls up in place of the last.
                property real roll: 0
                readonly property string said: root.stage || (root.mode === "stopping" ? qsTr("Closing…") : qsTr("Starting…"))
                onSaidChanged: {
                    if (!Motion.full || !root.visible) return
                    if (root.sounds) Sounds.play("launch-stage")
                    rolling.restart()
                }
                NumberAnimation on roll { id: rolling; running: false; from: 1; to: 0; duration: Motion.ms(360); easing.type: Easing.OutCubic }
                Text {
                    opacity: 1 - words.roll
                    // By id: in a Translate, "parent" is the launch screen's own,
                    // and a NaN offset hid this line altogether.
                    transform: Translate { y: 22 * words.roll }
                    text: words.said
                    color: Qt.rgba(1, 1, 1, 0.92)
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.Medium
                }
                Text {
                    visible: root.detail !== ""
                    text: root.detail
                    color: Qt.rgba(1, 1, 1, 0.72)
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                }
                Text {   // a slow store: said from the start, so the wait is no surprise
                    visible: root.mode === "starting" && text !== ""
                    text: Format.slowStart(root.game)
                    color: Qt.rgba(1, 1, 1, 0.72)
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                }
            }
        }
    }
}
