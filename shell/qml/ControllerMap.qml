import QtQuick
import QtQuick.Shapes
import Mudos

// The pad as a line drawing (OBS-09), every control called out beside it in
// two columns: its glyph, then what it does in this game (keyboard and mouse)
// or its name (buttons straight to the game), a leader line running to it.
// Vector throughout, so it stays crisp at any size: dark ink on the Blades
// metal, light lines on Liquid's glass. Bindings use the engine's positional
// names; each glyph follows the connected pad's labels.
Item {
    id: map
    property var profile
    property bool onBlade: false
    readonly property bool keyboard: !!profile && profile.mode === "kbm"
    // A gamepad-mode layout the input engine plays (a Steam layout, gyro,
    // paddles): what it changes is called out; the rest plays as the pad.
    readonly property var layout: !!profile && profile.mode === "gamepad" && profile.layout ? profile.layout : null
    readonly property bool remapped: !!layout

    readonly property color ink: onBlade ? "#161b1f" : Theme.text
    readonly property color inkDim: onBlade ? "#3d454b" : Theme.textDim
    readonly property color line: onBlade ? "#2a3237" : Qt.rgba(1, 1, 1, 0.82)
    readonly property color bodyFill: onBlade ? Qt.rgba(1, 1, 1, 0.42) : Qt.rgba(1, 1, 1, 0.06)
    readonly property color partFill: onBlade ? Qt.rgba(1, 1, 1, 0.78) : Qt.rgba(1, 1, 1, 0.14)
    readonly property color chipFill: onBlade ? "#2a3237" : Qt.rgba(1, 1, 1, 0.16)
    readonly property real stroke: Math.max(2, pad.width * 0.006)

    // ---- geometry -------------------------------------------------------------
    readonly property var leftControls: ["lt", "lb", "ls", "select", "up", "left", "right", "down"]
    readonly property var rightControls: ["rt", "rb", "y", "b", "x", "a", "start", "rs"]
    readonly property real captionH: remapped ? 150 : 96
    readonly property real rowH: Math.min(66, (height - captionH) / leftControls.length)
    readonly property real colW: Math.min(280, width * 0.27)
    readonly property real gap: 18
    readonly property real colTop: Math.max(0, pad.y + pad.height / 2 - leftControls.length * rowH / 2)
    // Where each control is on the drawing, in units of its width (y too), and
    // how far its edge is from there (a leader stops at the edge).
    readonly property var spots: ({
        lt: [0.255, 0.030, 0.03], rt: [0.745, 0.030, 0.03],
        lb: [0.215, 0.098, 0.012], rb: [0.785, 0.098, 0.012],
        ls: [0.25, 0.25, 0.058], rs: [0.63, 0.37, 0.058],
        select: [0.415, 0.25, 0.022], start: [0.585, 0.25, 0.022], guide: [0.5, 0.19, 0.03],
        up: [0.37, 0.33, 0.012], down: [0.37, 0.41, 0.012], left: [0.33, 0.37, 0.012], right: [0.41, 0.37, 0.012],
        y: [0.75, 0.19, 0.029], x: [0.69, 0.25, 0.029], b: [0.81, 0.25, 0.029], a: [0.75, 0.31, 0.029]
    })
    function spot(control) {
        const s = spots[control]
        return Qt.point(pad.x + s[0] * pad.width, pad.y + s[1] * pad.width)
    }

    // ---- what each control says ----------------------------------------------
    readonly property var names: ({
        lt: qsTr("Left trigger"), rt: qsTr("Right trigger"), lb: qsTr("Left bumper"), rb: qsTr("Right bumper"),
        ls: qsTr("Left stick"), rs: qsTr("Right stick"),
        up: qsTr("D-pad up"), down: qsTr("D-pad down"), left: qsTr("D-pad left"), right: qsTr("D-pad right")
    })
    // Face, View and Menu buttons by the connected pad's own labels (✕, Options…).
    function name(control) { return names[control] || qsTr("%1 button").arg(Buttons.label(control) || control) }
    function glyph(control) {
        return ({ ls: "LS", rs: "RS", up: "↑", down: "↓", left: "←", right: "→" })[control]
               || Buttons.label(control) || control.toUpperCase()
    }
    readonly property var keyNames: ({
        Control_L: "Ctrl", Control_R: "Right Ctrl", Shift_L: "Shift", Shift_R: "Right Shift",
        Alt_L: "Alt", Alt_R: "Alt Gr", Super_L: "Super", space: "Space", Return: "Enter", Escape: "Esc",
        Tab: "Tab", BackSpace: "Backspace", Delete: "Delete", Insert: "Insert", Home: "Home", End: "End",
        Prior: "Page Up", Next: "Page Down", Caps_Lock: "Caps Lock", Up: "↑", Down: "↓", Left: "←", Right: "→",
        period: ".", comma: ",", minus: "-", equal: "=", semicolon: ";", apostrophe: "'", slash: "/",
        backslash: "\\", bracketleft: "[", bracketright: "]", grave: "`"
    })
    readonly property var mouseNames: ({
        "mouse:1": qsTr("Left click"), "mouse:2": qsTr("Middle click"), "mouse:3": qsTr("Right click"),
        "mouse:4": qsTr("Scroll up"), "mouse:5": qsTr("Scroll down")
    })
    function action(value) {
        if (!value) return qsTr("Unbound")
        if (mouseNames[value]) return mouseNames[value]
        return value.replace(/^key:/, "").split("+").map(k => keyNames[k] || (k.length === 1 ? k.toUpperCase() : k)).join(" + ")
    }
    function stickMode(mode) {
        return ({ wasd: "WASD", arrows: qsTr("Arrow keys"), mouse: qsTr("Mouse"), scroll: qsTr("Scroll wheel") })[mode]
               || qsTr("Off")
    }
    // ---- a layout's outputs, in words --------------------------------------------
    readonly property var padNames: ({ ls: "l3", rs: "r3" })
    function output(o) {
        if (typeof o !== "string") return ""
        const [kind, rest] = [o.slice(0, o.indexOf(":")), o.slice(o.indexOf(":") + 1)]
        if (kind === "pad") {
            const stick = /^(l|r)s_(up|down|left|right)$/.exec(rest)
            if (stick) return qsTr("%1 %2").arg(stick[1] === "l" ? qsTr("Left stick") : qsTr("Right stick"))
                                         .arg(({ up: "↑", down: "↓", left: "←", right: "→" })[stick[2]])
            return rest === "l3" ? qsTr("Left stick click") : rest === "r3" ? qsTr("Right stick click") : name(rest)
        }
        if (kind === "key") return action(o)
        if (kind === "mouse") return mouseNames[o] || (rest === "8" ? qsTr("Mouse back") : rest === "9" ? qsTr("Mouse forward") : o)
        if (kind === "layer") return rest.startsWith("shift") ? qsTr("Hold: mode shift") : qsTr("Hold %1").arg(setName(rest))
        if (kind === "toggle") return qsTr("%1 on/off").arg(setName(rest))
        if (kind === "on") return qsTr("%1 on").arg(setName(rest))
        if (kind === "off") return qsTr("%1 off").arg(setName(rest))
        if (kind === "set") return qsTr("Switch to %1").arg(rest === "" ? qsTr("the first set") : setName(rest))
        return ""
    }
    // A layer's or action set's name, as its layout gives it ("Driving").
    function setName(n) {
        const given = (layout.names || {})[n]
        if (given) return given
        const m = /^(layer|set)(\d+)$/.exec(n)
        return m ? (m[1] === "set" ? qsTr("set %1").arg(m[2]) : qsTr("layer %1").arg(m[2])) : n
    }
    function outputs(v) {
        if (v === undefined || v === null) return ""
        if (Array.isArray(v)) return v.length ? v.map(output).filter(t => t).join(" + ") : qsTr("Nothing")
        if (typeof v === "string") return output(v)
        // Activators: what a press does, then a hold or double press.
        const parts = []
        if (v.press !== undefined) parts.push(outputs(v.press) + (v.turbo ? qsTr(" (turbo)") : ""))
        if (v.tap !== undefined) parts.push(qsTr("tap: %1").arg(outputs(v.tap)))
        if (v.long !== undefined) parts.push(qsTr("hold: %1").arg(outputs(v.long)))
        if (v.double !== undefined) parts.push(qsTr("double: %1").arg(outputs(v.double)))
        if (v.release !== undefined) parts.push(qsTr("release: %1").arg(outputs(v.release)))
        return parts.join(", ")
    }
    function stickWords(s, left) {
        if (!s) return ""
        if (s.mode === "joystick") return ((s.target || (left ? "left" : "right")) === "left" ? qsTr("Left stick") : qsTr("Right stick")) + (s.invertY ? qsTr(" (invert Y)") : "")
        if (s.mode === "dpad" && (s.up || s.down || s.left || s.right))
            return ["up", "down", "left", "right"].map(d => outputs(s[d])).filter(t => t).join(" / ")
        if (s.mode === "menu") return menuWords(s)
        return ({ none: qsTr("Off"), dpad: qsTr("D-pad"), wasd: "WASD", arrows: qsTr("Arrow keys"), mouse: qsTr("Mouse"),
                  scroll: qsTr("Scroll wheel"), flick: qsTr("Flick stick") })[s.mode] || ""
    }
    function menuWords(m) {
        const items = (m.outputs || []).map((o, i) => ((m.labels || [])[i]) || outputs(o)).filter(t => t)
        const kind = m.kind === "radial" ? qsTr("Radial menu") : qsTr("Touch menu")
        return items.length ? qsTr("%1: %2").arg(kind).arg(items.slice(0, 4).join(", ") + (items.length > 4 ? "…" : "")) : kind
    }
    function triggerWords(t) {
        if (!t) return ""
        if (t.mode === "none") return qsTr("Off")
        if (t.mode === "trigger") return t.target === "left" ? name("lt") : t.target === "right" ? name("rt") : ""
        const soft = outputs(t.soft), full = outputs(t.full)
        return soft && full && soft !== full ? qsTr("%1, pulled: %2").arg(soft).arg(full) : (full || soft)
    }
    function padWords(p) {
        if (!p) return ""
        if (p.mode === "menu") return menuWords(p)
        if (p.mode === "button") return p.touch ? qsTr("touch: %1").arg(outputs(p.touch)) : qsTr("A button")
        return ({ none: qsTr("Nothing"), mouse: qsTr("Mouse"), scroll: qsTr("Scroll wheel"), dpad: qsTr("D-pad"),
                  buttons: qsTr("Buttons"),
                  joystick: p.target === "left" ? qsTr("Left stick") : qsTr("Right stick") })[p.mode] || ""
    }
    // What the layout calls a button's binding ("Superman"), else its outputs.
    function named(button, fallback) {
        const label = (layout.labels || {})[button]
        return label || fallback
    }
    function layoutSays(control) {
        const buttons = layout.buttons || {}
        const labels = layout.labels || {}
        let said = ""
        if (control === "ls" || control === "rs") {
            const left = control === "ls"
            const move = stickWords(layout[left ? "leftStick" : "rightStick"], left)
            const click = labels[left ? "l3" : "r3"] || outputs(buttons[left ? "l3" : "r3"])
            said = [move, click ? qsTr("click %1").arg(click) : ""].filter(t => t).join(", ")
        } else if (control === "lt" || control === "rt") {
            said = labels[control] || triggerWords(layout[control === "lt" ? "leftTrigger" : "rightTrigger"]) || outputs(buttons[control])
        } else {
            said = labels[control] || outputs(buttons[control])
        }
        return said
    }
    // What the layout changes that the drawing has no place for: back
    // paddles, trackpads, gyro, layers.
    readonly property string extras: {
        if (!layout) return ""
        const buttons = layout.buttons || {}
        const out = []
        for (const b of ["l4", "l5", "r4", "r5"])
            if (buttons[b] !== undefined && outputs(buttons[b]) !== qsTr("Nothing"))
                out.push(qsTr("%1: %2").arg(b.toUpperCase()).arg(named(b, outputs(buttons[b]))))
        const pads = [["leftPad", qsTr("Left trackpad")], ["rightPad", qsTr("Right trackpad")], ["centerPad", qsTr("Touchpad")]]
        for (const [key, label] of pads)
            if (layout[key] && layout[key].mode !== "none") out.push(qsTr("%1: %2").arg(label).arg(padWords(layout[key])))
        const g = layout.gyro
        if (g && g.mode !== "off") {
            const how = g.mode === "mouse" ? qsTr("aims like a mouse") : qsTr("aims like the right stick")
            const when = ({ always: "", "touch:r3": qsTr("while touching the right stick"),
                            "touch:rpad": qsTr("while touching the right trackpad"),
                            "touch:lpad": qsTr("while touching the left trackpad") })[g.enable || "always"]
            out.push(qsTr("Gyro %1").arg(how) + (when === undefined ? qsTr(" (%1)").arg(g.enable) : when ? " " + when : ""))
        }
        if (layout.layers && Object.keys(layout.layers).length)
            out.push(qsTr("%1 layers").arg(Format.number(Object.keys(layout.layers).length)))
        if (layout.sets && Object.keys(layout.sets).length)
            out.push(qsTr("%1 action sets").arg(Format.number(Object.keys(layout.sets).length + 1)))
        return out.join("; ")   // (their own words have commas)
    }

    function says(control) {
        if (layout) return layoutSays(control) || name(control)
        if (!keyboard) return name(control)
        if (control === "ls" || control === "rs") {
            const left = control === "ls"
            const click = (profile.bindings || {})[left ? "l3" : "r3"]
            const move = stickMode(left ? profile.leftStick : profile.rightStick)
            return click ? qsTr("%1, click %2").arg(move).arg(action(click)) : move
        }
        return action((profile.bindings || {})[control])
    }

    // ---- the drawing ----------------------------------------------------------
    Item {
        id: pad
        readonly property real avail: map.width - 2 * (map.colW + map.gap)
        width: Math.max(120, Math.min(avail, (map.height - map.captionH) / 0.68))
        height: width * 0.68
        x: map.colW + map.gap + (avail - width) / 2
        y: Math.max(0, (map.height - map.captionH - height) / 2)
        function p(x, y) { return (x * width).toFixed(1) + " " + (y * width).toFixed(1) }

        // Triggers, behind the body
        Repeater {
            model: [0.20, 0.69]
            Rectangle {
                required property real modelData
                x: modelData * pad.width; y: 0
                width: 0.11 * pad.width; height: 0.085 * pad.width
                radius: width * 0.28
                color: map.partFill
                border.color: map.line; border.width: map.stroke
            }
        }
        Shape {   // the body
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: map.line; strokeWidth: map.stroke; fillColor: map.bodyFill
                joinStyle: ShapePath.RoundJoin
                PathSvg {
                    path: "M " + pad.p(0.50, 0.115) + " L " + pad.p(0.34, 0.115)
                        + " C " + pad.p(0.27, 0.115) + " " + pad.p(0.22, 0.105) + " " + pad.p(0.17, 0.135)
                        + " C " + pad.p(0.10, 0.17) + " " + pad.p(0.065, 0.28) + " " + pad.p(0.05, 0.42)
                        + " C " + pad.p(0.035, 0.55) + " " + pad.p(0.065, 0.645) + " " + pad.p(0.135, 0.65)
                        + " C " + pad.p(0.195, 0.655) + " " + pad.p(0.225, 0.60) + " " + pad.p(0.27, 0.535)
                        + " C " + pad.p(0.30, 0.49) + " " + pad.p(0.34, 0.475) + " " + pad.p(0.40, 0.475)
                        + " L " + pad.p(0.60, 0.475)
                        + " C " + pad.p(0.66, 0.475) + " " + pad.p(0.70, 0.49) + " " + pad.p(0.73, 0.535)
                        + " C " + pad.p(0.775, 0.60) + " " + pad.p(0.805, 0.655) + " " + pad.p(0.865, 0.65)
                        + " C " + pad.p(0.935, 0.645) + " " + pad.p(0.965, 0.55) + " " + pad.p(0.95, 0.42)
                        + " C " + pad.p(0.935, 0.28) + " " + pad.p(0.90, 0.17) + " " + pad.p(0.83, 0.135)
                        + " C " + pad.p(0.78, 0.105) + " " + pad.p(0.73, 0.115) + " " + pad.p(0.66, 0.115) + " Z"
                }
            }
        }
        Repeater {   // bumpers: a raised band along each shoulder
            model: [false, true]
            Shape {
                id: bumper
                required property bool modelData
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                readonly property string arc: modelData
                    ? "M " + pad.p(0.825, 0.118) + " C " + pad.p(0.785, 0.08) + " " + pad.p(0.72, 0.078) + " " + pad.p(0.665, 0.098)
                    : "M " + pad.p(0.175, 0.118) + " C " + pad.p(0.215, 0.08) + " " + pad.p(0.28, 0.078) + " " + pad.p(0.335, 0.098)
                ShapePath {
                    strokeColor: map.line; strokeWidth: 0.026 * pad.width + 2 * map.stroke
                    fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathSvg { path: bumper.arc }
                }
                ShapePath {
                    strokeColor: map.partFill; strokeWidth: 0.026 * pad.width
                    fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathSvg { path: bumper.arc }
                }
            }
        }
        Shape {   // the d-pad: one plus-shaped outline
            id: dpad
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            readonly property real cx: 0.37
            readonly property real cy: 0.37
            readonly property real a: 0.019
            readonly property real l: 0.058
            ShapePath {
                strokeColor: map.line; strokeWidth: map.stroke; fillColor: map.partFill
                joinStyle: ShapePath.RoundJoin
                PathSvg {
                    readonly property var s: dpad
                    path: "M " + pad.p(s.cx - s.a, s.cy - s.l) + " L " + pad.p(s.cx + s.a, s.cy - s.l)
                        + " L " + pad.p(s.cx + s.a, s.cy - s.a) + " L " + pad.p(s.cx + s.l, s.cy - s.a)
                        + " L " + pad.p(s.cx + s.l, s.cy + s.a) + " L " + pad.p(s.cx + s.a, s.cy + s.a)
                        + " L " + pad.p(s.cx + s.a, s.cy + s.l) + " L " + pad.p(s.cx - s.a, s.cy + s.l)
                        + " L " + pad.p(s.cx - s.a, s.cy + s.a) + " L " + pad.p(s.cx - s.l, s.cy + s.a)
                        + " L " + pad.p(s.cx - s.l, s.cy - s.a) + " L " + pad.p(s.cx - s.a, s.cy - s.a) + " Z"
                }
            }
        }
        Repeater {   // sticks: a ring and its cap
            model: ["ls", "rs"]
            Item {
                required property string modelData
                readonly property var s: map.spots[modelData]
                x: s[0] * pad.width; y: s[1] * pad.width
                Rectangle {
                    anchors.centerIn: parent
                    width: 2 * 0.058 * pad.width; height: width; radius: width / 2
                    color: map.bodyFill; border.color: map.line; border.width: map.stroke
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 2 * 0.038 * pad.width; height: width; radius: width / 2
                    color: map.partFill; border.color: map.line; border.width: map.stroke
                }
            }
        }
        Repeater {   // View, Menu and Guide
            model: ["select", "start", "guide"]
            Rectangle {
                required property string modelData
                readonly property var s: map.spots[modelData]
                readonly property bool round: modelData === "guide"
                width: (round ? 0.06 : 0.044) * pad.width
                height: (round ? 0.06 : 0.028) * pad.width
                radius: height / 2
                x: s[0] * pad.width - width / 2; y: s[1] * pad.width - height / 2
                color: map.partFill; border.color: round ? Theme.accent : map.line; border.width: map.stroke
            }
        }
        Repeater {   // the face buttons, in their own colours with their own letters
            model: ["y", "x", "b", "a"]
            Rectangle {
                required property string modelData
                readonly property var s: map.spots[modelData]
                width: 2 * 0.029 * pad.width; height: width; radius: width / 2
                x: s[0] * pad.width - width / 2; y: s[1] * pad.width - height / 2
                color: Buttons.color(modelData)
                border.color: map.line; border.width: map.stroke
                Text {
                    anchors.centerIn: parent
                    text: Buttons.label(modelData)
                    color: "#14181b"
                    font.family: Theme.font
                    font.weight: Font.Bold
                    font.pixelSize: Math.max(12, parent.height * 0.56)
                }
            }
        }
    }

    // ---- callouts ---------------------------------------------------------------
    // Leader lines first, so the columns' chips sit over their ends.
    Repeater {
        model: map.leftControls.map((c, i) => ({ control: c, row: i, right: false }))
               .concat(map.rightControls.map((c, i) => ({ control: c, row: i, right: true })))
        Shape {
            id: leader
            required property var modelData
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            readonly property real fromX: modelData.right ? map.width - map.colW - 4 : map.colW + 4
            readonly property real fromY: map.colTop + (modelData.row + 0.5) * map.rowH
            readonly property point to: map.spot(modelData.control)
            // Stop at the control's edge, not over its label.
            readonly property real len: Math.max(1, Math.hypot(to.x - fromX, to.y - fromY))
            readonly property real edge: map.spots[modelData.control][2] * pad.width + 3
            readonly property real toX: to.x - (to.x - fromX) / len * edge
            readonly property real toY: to.y - (to.y - fromY) / len * edge
            ShapePath {
                strokeColor: map.inkDim; strokeWidth: 2; fillColor: "transparent"
                startX: leader.fromX; startY: leader.fromY
                PathLine { x: leader.toX; y: leader.toY }
            }
            Rectangle {
                x: leader.toX - 4; y: leader.toY - 4
                width: 8; height: 8; radius: 4
                color: map.inkDim
            }
        }
    }
    component Callout: Item {
        id: callout
        property string control
        property bool rightSide
        width: map.colW
        height: map.rowH
        readonly property bool face: ["a", "b", "x", "y"].indexOf(control) >= 0
        Rectangle {   // the glyph, at the end nearest the pad
            id: chip
            anchors.verticalCenter: parent.verticalCenter
            x: callout.rightSide ? 0 : parent.width - width
            height: Math.min(44, callout.height - 10)
            width: callout.face ? height : Math.max(height, chipText.implicitWidth + 22)
            radius: callout.face ? height / 2 : 8
            color: callout.face ? Buttons.color(callout.control) : map.chipFill
            border.color: map.onBlade ? "#14181b" : Qt.rgba(1, 1, 1, 0.35)
            border.width: callout.face ? 2 : 1
            Text {
                id: chipText
                anchors.centerIn: parent
                text: map.glyph(callout.control)
                color: callout.face ? "#14181b" : (map.onBlade ? "white" : Theme.text)
                font.family: Theme.font
                font.weight: Font.Bold
                font.pixelSize: Theme.textSmall
            }
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            x: callout.rightSide ? chip.width + 14 : 0
            width: parent.width - chip.width - 14
            horizontalAlignment: callout.rightSide ? Text.AlignLeft : Text.AlignRight
            readonly property bool changed: map.keyboard || (map.remapped && map.layoutSays(callout.control) !== "")
            text: map.says(callout.control)
            color: changed ? map.ink : map.inkDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            font.weight: changed ? Font.DemiBold : Font.Normal
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.textSmall
            elide: callout.rightSide ? Text.ElideRight : Text.ElideLeft
        }
    }
    Column {
        x: 0; y: map.colTop
        Repeater {
            model: map.leftControls
            Callout { required property string modelData; control: modelData; rightSide: false }
        }
    }
    Column {
        x: map.width - map.colW; y: map.colTop
        Repeater {
            model: map.rightControls
            Callout { required property string modelData; control: modelData; rightSide: true }
        }
    }

    Column {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
        width: parent.width
        spacing: 6
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: map.keyboard ? qsTr("Keyboard and mouse for this game")
                  : map.remapped ? qsTr("Remapped for this game: the rest plays as the controller")
                  : qsTr("Buttons go directly to the game.")
            color: map.ink
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            width: parent.width
            visible: text !== ""
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            text: map.extras
            color: map.ink
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("Guide opens the console menu")
            color: map.inkDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }
}
