import QtQuick
import Mudos

// Physical controls in their pad positions. Bindings use the engine's
// positional names, while each glyph follows the connected pad's labels.
Item {
    id: map
    property var profile
    property bool onBlade: false
    readonly property color bindingText: onBlade ? "#1a2024" : Theme.text
    readonly property color labelText: onBlade ? "#444b51" : Theme.textDim
    readonly property bool keyboard: !!profile && profile.mode === "kbm"
    readonly property var labels: ({
        l3: "L3", r3: "R3", ls: "Left stick", rs: "Right stick", guide: "◉",
        up: "↑", down: "↓", left: "←", right: "→"
    })
    // Measured against the controller illustration, in its own image space.
    readonly property var positions: [
        ["lt", .31, .043], ["rt", .69, .043],
        ["lb", .27, .106], ["rb", .73, .106],
        ["l3", .244, .324], ["r3", .616, .547],
        ["select", .409, .308], ["guide", .50, .310], ["start", .59, .308],
        ["y", .756, .226], ["x", .696, .32], ["b", .82, .32], ["a", .756, .413],
        ["up", .366, .494], ["left", .319, .562], ["right", .413, .562], ["down", .366, .636]
    ]
    function label(control) { return labels[control] || Buttons.label(control) || control }
    function binding(button) {
        if (button === "guide") return "Console menu"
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
    Image {
        id: controller
        anchors.centerIn: parent
        anchors.verticalCenterOffset: map.keyboard ? -43 : -20
        width: Math.min(parent.width - (map.keyboard ? 430 : 80), parent.height * 1.18)
        height: width * 2 / 3
        source: "qrc:/qt/qml/Mudos/assets/controller-front.png"
        fillMode: Image.PreserveAspectFit
        smooth: true
        Repeater {
            model: map.positions
            Text {
                required property var modelData
                x: controller.width * modelData[1] - width / 2
                y: controller.height * modelData[2] - height / 2
                text: map.label(modelData[0])
                font.family: Theme.font
                font.weight: Font.DemiBold
                font.pixelSize: Theme.textSmall
                color: Buttons.color(modelData[0])
                style: Text.Outline
                styleColor: "#11161b"
            }
        }
    }

    component BindingsColumn: Column {
        property var controls: []
        width: 200
        spacing: 8
        Repeater {
            model: parent.controls
            Row {
                required property string modelData
                spacing: 10
                Text {
                    width: 68
                    text: map.label(parent.modelData)
                    color: map.labelText
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
                Text {
                    width: 118
                    text: map.binding(parent.modelData)
                    color: map.bindingText
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 18
                    elide: Text.ElideRight
                }
            }
        }
    }
    BindingsColumn {
        anchors { left: parent.left; verticalCenter: controller.verticalCenter }
        visible: map.keyboard
        controls: ["lt", "lb", "l3", "select", "up", "down", "left", "right"]
    }
    BindingsColumn {
        anchors { right: parent.right; verticalCenter: controller.verticalCenter }
        visible: map.keyboard
        controls: ["rt", "rb", "r3", "start", "y", "x", "b", "a"]
    }
    Text {
        anchors { horizontalCenter: parent.horizontalCenter; top: controller.bottom; topMargin: 20 }
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: map.keyboard ? "Left stick   " + map.binding("ls") + "     · Right stick   " + map.binding("rs")
                           : "Buttons go directly to the game."
        color: map.bindingText
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
    Text {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
        text: "Guide opens the console menu"
        color: map.labelText
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
}
