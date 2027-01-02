pragma Singleton
import QtQuick
import Mudos

// Controller buttons as the key codes Gamepad delivers, plus their on-screen labels.
QtObject {
    readonly property int a: Qt.Key_Return
    readonly property int b: Qt.Key_Escape
    readonly property int x: Qt.Key_F13
    readonly property int y: Qt.Key_F14
    readonly property int lb: Qt.Key_F15
    readonly property int rb: Qt.Key_F16
    readonly property int lt: Qt.Key_F17
    readonly property int rt: Qt.Key_F18
    readonly property int start: Qt.Key_F19
    readonly property int select: Qt.Key_F20

    // A real keyboard's keys arrive as these too (Gamepad::deskInput): X, Y,
    // Q and E (or Page Up and Down), [ and ], M, V, and Home for the Guide.
    function is(event, button) {
        if (event.key === button) return true
        if (button === a) return event.key === Qt.Key_Enter || event.key === Qt.Key_Space
        if (button === b) return event.key === Qt.Key_Backspace
        return false
    }

    // What to press: on the keyboard when that was used last.
    readonly property var keys: ({ a: "Enter", b: "Esc", x: "X", y: "Y", lb: "Q", rb: "E", lt: "[", rt: "]",
                                   start: "M", select: "V", guide: "Home" })
    function label(button) {
        return Gamepad.keyboard && keys[button] || padLabel(button)
    }
    // The controller's own name for it, whatever was used last.
    function padLabel(button) {
        if (button === "lr") return "◀ ▶"    // the d-pad's left and right
        if (button === "guide") return "Guide"
        const s = Gamepad.style
        if (s === "playstation")
            return ({ a: "✕", b: "○", x: "□", y: "△", lb: "L1", rb: "R1", lt: "L2", rt: "R2",
                      start: "Options", select: "Share" })[button]
        if (s === "nintendo")
            return ({ a: "B", b: "A", x: "Y", y: "X", lb: "L", rb: "R", lt: "ZL", rt: "ZR",
                      start: "+", select: "−" })[button]
        return ({ a: "A", b: "B", x: "X", y: "Y", lb: "LB", rb: "RB", lt: "LT", rt: "RT",
                  start: "Menu", select: "View" })[button]
    }
    function color(button) {
        if (Gamepad.style !== "xbox") return "#d7dde6"
        return ({ a: "#5ec26a", b: "#e5534b", x: "#4c8dff", y: "#f2c84b" })[button] || "#d7dde6"
    }
}
