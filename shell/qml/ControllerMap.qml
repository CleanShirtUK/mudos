import QtQuick
import Mudos

// Physical controls in their pad positions. Bindings use the engine's
// positional names, while each glyph follows the connected pad's labels.
Item {
    id: map
    property var profile
    readonly property bool keyboard: profile && profile.mode === "kbm"
    readonly property var labels: ({
        l3: "L3", r3: "R3", ls: "Left stick", rs: "Right stick",
        up: "↑", down: "↓", left: "←", right: "→"
    })
    readonly property var positions: [
        ["lt", 0.19, 0.08], ["rt", 0.81, 0.08],
        ["lb", 0.19, 0.22], ["rb", 0.81, 0.22],
        ["ls", 0.14, 0.42], ["l3", 0.14, 0.56],
        ["select", 0.38, 0.36], ["guide", 0.50, 0.50], ["start", 0.62, 0.36],
        ["y", 0.81, 0.37], ["x", 0.70, 0.49], ["b", 0.92, 0.49], ["a", 0.81, 0.61],
        ["up", 0.33, 0.60], ["left", 0.22, 0.72], ["right", 0.44, 0.72], ["down", 0.33, 0.84],
        ["rs", 0.64, 0.73], ["r3", 0.64, 0.87]
    ]
    function binding(button) {
        if (button === "guide") return "Console menu"
        if (!keyboard) return "Game input"
        if (button === "ls" || button === "rs") {
            const stick = button === "ls" ? profile.leftStick : profile.rightStick
            return ({wasd: "WASD", arrows: "Arrow keys", mouse: "Mouse", scroll: "Wheel", none: "Disabled"})[stick] || "Disabled"
        }
        const value = (profile.bindings || {})[button] || ""
        const names = {"mouse:1": "Left click", "mouse:2": "Middle click", "mouse:3": "Right click",
                       "mouse:4": "Scroll up", "mouse:5": "Scroll down", "key:Shift_L": "Left Shift",
                       "key:Control_L": "Left Ctrl", "key:Alt_L": "Left Alt", "key:space": "Space"}
        if (!value) return "Unbound"
        const key = value.replace(/^key:/, "")
        return names[value] || (key.length === 1 ? key.toUpperCase() : key)
    }
    Rectangle {
        anchors { fill: parent; topMargin: parent.height * 0.12; leftMargin: 18; rightMargin: 18 }
        radius: height * 0.28
        color: Theme.fade(Theme.surfaceHigh, 0.65)
        border.color: Theme.glassRim
        border.width: 2
    }
    Repeater {
        model: map.positions
        delegate: Column {
            required property var modelData
            readonly property string control: modelData[0]
            width: map.width * (control === "guide" ? 0.15 : 0.105)
            x: map.width * modelData[1] - width / 2
            y: map.height * modelData[2] - height / 2
            spacing: 3
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.max(44, glyph.implicitWidth + 20)
                height: 37
                radius: Theme.pill(height)
                color: Theme.surfaceHigh
                border.color: Buttons.color(parent.control)
                Text {
                    id: glyph
                    anchors.centerIn: parent
                    text: map.labels[parent.parent.control] || Buttons.label(parent.parent.control)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: map.binding(parent.control)
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                minimumPixelSize: 15
                fontSizeMode: Text.HorizontalFit
                color: Theme.text
            }
        }
    }
}
