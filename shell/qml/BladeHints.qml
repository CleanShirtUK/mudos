import QtQuick
import Mudos

// Blades: the buttons, on the band across the foot, where they sit on the
// controller: Y over X at the left, B over A at the right, the ones with
// nothing to do faint. Anything else (Menu, the bumpers) is centred between them.
Item {
    id: bar
    property var hints: []
    property real inset: 120
    readonly property var others: hints.filter(h => !["a", "b", "x", "y"].includes(h.button) && h.text)
    function textOf(key) { const h = hints.find(x => x.button === key); return h ? h.text : "" }

    component Face: Item {
        id: face
        required property string key
        property bool atRight: false
        readonly property string said: bar.textOf(key)
        readonly property bool on: said !== ""
        width: 38; height: 38
        Rectangle {
            id: ball
            anchors.fill: parent
            radius: 19
            readonly property color tone: ({ a: "#3f9a2c", b: "#c8261d", x: "#2463b8", y: "#e2b41a" })[face.key]
            opacity: face.on ? 1 : 0.34
            gradient: Gradient {
                GradientStop { position: 0.0; color: face.on ? Qt.lighter(ball.tone, 1.55) : "#ffffff" }
                GradientStop { position: 0.5; color: face.on ? ball.tone : "#dfe3e2" }
                GradientStop { position: 1.0; color: face.on ? Qt.darker(ball.tone, 1.7) : "#b9bfbd" }
            }
            border.width: 1
            border.color: Qt.rgba(0, 0, 0, 0.5)
            Text {
                anchors.centerIn: parent
                text: Buttons.label(face.key)
                color: face.on && face.key !== "y" ? "#ffffff" : "#1a1d1c"
                font.family: Theme.font
                font.pixelSize: text.length < 3 ? 24 : 13     // a keyboard's "Enter"
                font.weight: Font.Bold
            }
        }
        Text {
            visible: face.on
            anchors { verticalCenter: parent.verticalCenter; left: face.atRight ? undefined : parent.right; right: face.atRight ? parent.left : undefined; margins: 12 }
            text: face.said
            textFormat: Text.PlainText
            color: Theme.barText
            font.family: Theme.font
            font.pixelSize: Theme.textSmall + 2
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.45)
        }
    }
    Face { id: y_; key: "y"; x: bar.inset + 24; y: 26 }
    Face { id: x_; key: "x"; x: bar.inset; y: 74 }
    Face { key: "b"; atRight: true; x: bar.width - bar.inset - 38 - 24; y: 26 }
    Face { key: "a"; atRight: true; x: bar.width - bar.inset - 38; y: 74 }
    // The rest, in the middle of the band: on one line, or two where that
    // would run into the ones at its sides.
    readonly property int perRow: one.width <= width - 2 * (inset + 300) ? 6 : Math.ceil(others.length / 2)
    component Line: Row {
        property var keys: []
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 36
        Repeater {
            model: parent.keys
            ButtonHint { required property var modelData; button: modelData.button; text: modelData.text; ink: Theme.barText }
        }
    }
    Line { id: one; visible: false; keys: bar.others }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 69 - height / 2        // level with the middle of the buttons at its sides
        spacing: 8
        Line { keys: bar.others.slice(0, bar.perRow) }
        Line { visible: keys.length > 0; keys: bar.others.slice(bar.perRow) }
    }
}
