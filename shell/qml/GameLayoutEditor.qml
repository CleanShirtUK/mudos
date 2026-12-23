import QtQuick
import Mudos

// What the gyro, trackpads and back paddles do in the running game (the
// input engine plays it: inputd/src/layout.rs). Saved as the game's Custom
// controls in gamepad mode; whatever else the layout holds (a Steam
// layout's bindings, say) is kept.
SubPage {
    id: page
    property string gameId: ""
    property string gameTitle: ""
    property var initialProfile: null
    property var onSaved: null
    property var onClose: () => shell.pop()

    title: qsTr("Gyro, trackpads and paddles · %1").arg(gameTitle || qsTr("Game"))
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]
    onBack: function() { onClose(); return true }

    property var layout: ({})
    property bool saving: false

    // What the connected pads have (the input engine tells; without it, all).
    readonly property var pads: Gamepad.controllers.slice()
    readonly property bool engine: pads.some(p => p.gyro !== undefined)
    readonly property bool hasGyro: !engine || pads.some(p => p.gyro)
    readonly property int touchpads: engine ? Math.max(0, ...pads.map(p => p.touchpads || 0)) : 2
    readonly property int paddles: engine ? Math.max(0, ...pads.map(p => p.paddles || 0)) : 4

    Component.onCompleted: {
        const src = initialProfile && initialProfile.mode === "gamepad" ? (initialProfile.layout || {}) : {}
        layout = JSON.parse(JSON.stringify(src))
        menu.forceActiveFocus()
    }

    function set(key, value) {
        const next = Object.assign({}, layout)
        if (value === null) delete next[key]
        else next[key] = value
        layout = next
    }
    function setButton(name, value) {
        const buttons = Object.assign({}, layout.buttons || {})
        if (value === "") delete buttons[name]
        else buttons[name] = value
        set("buttons", Object.keys(buttons).length ? buttons : null)
    }
    function label(choices, value) {
        const hit = choices.find(c => c.value === value)
        return hit ? hit.text : qsTr("Custom")
    }
    function pick(title, current, choices, apply) {
        picker.title = title
        picker.choose({ label: title, current: current, choices: choices, pick: apply })
    }

    readonly property var gyroModes: [
        { value: "off", text: qsTr("Off") },
        { value: "joystick", text: qsTr("Aim with the right stick") },
        { value: "mouse", text: qsTr("Aim like a mouse") },
    ]
    readonly property var gyroEnables: [
        { value: "touch:r3", text: qsTr("While touching the right stick") },
        { value: "hold:lt", text: qsTr("While holding the left trigger") },
        { value: "hold:l5", text: qsTr("While holding L5") },
        { value: "toggle:r5", text: qsTr("Turned on and off with R5") },
        { value: "always", text: qsTr("Always") },
    ]
    readonly property var gyroSpeeds: [1, 2, 3, 4, 5]
    readonly property var rightPadModes: [
        { value: "none", text: qsTr("Nothing") },
        { value: "mouse", text: qsTr("Mouse") },
        { value: "joystick", text: qsTr("Camera stick") },
        { value: "scroll", text: qsTr("Scroll wheel") },
        { value: "dpad", text: qsTr("D-pad (click)") },
    ]
    readonly property var leftPadModes: [
        { value: "none", text: qsTr("Nothing") },
        { value: "dpad", text: qsTr("D-pad (click)") },
        { value: "scroll", text: qsTr("Scroll wheel") },
        { value: "joystick-left", text: qsTr("Movement stick") },
        { value: "mouse", text: qsTr("Mouse") },
    ]
    readonly property var padButtons: [
        { value: "", text: qsTr("Nothing") },
        { value: "pad:a", text: qsTr("A") }, { value: "pad:b", text: qsTr("B") },
        { value: "pad:x", text: qsTr("X") }, { value: "pad:y", text: qsTr("Y") },
        { value: "pad:lb", text: qsTr("LB") }, { value: "pad:rb", text: qsTr("RB") },
        { value: "pad:lt", text: qsTr("LT") }, { value: "pad:rt", text: qsTr("RT") },
        { value: "pad:l3", text: qsTr("Left stick click") }, { value: "pad:r3", text: qsTr("Right stick click") },
        { value: "pad:up", text: qsTr("D-pad up") }, { value: "pad:down", text: qsTr("D-pad down") },
        { value: "pad:left", text: qsTr("D-pad left") }, { value: "pad:right", text: qsTr("D-pad right") },
        { value: "pad:start", text: qsTr("Start") }, { value: "pad:select", text: qsTr("Select") },
    ]

    readonly property var gyro: layout.gyro || ({ mode: "off" })
    // One speed for both kinds of aim: 1 (slow) to 5 (fast).
    function gyroSpeed() {
        if (gyro.mode === "mouse") return Math.max(1, Math.min(5, Math.round((gyro.sensitivity || 16) / 8)))
        return Math.max(1, Math.min(5, Math.round(720 / (gyro.fullDps || 240) - 1)))
    }
    function setGyro(changes) {
        const next = Object.assign({ mode: "off", enable: "touch:r3" }, gyro, changes)
        if (next.mode === "off") { set("gyro", null); return }
        const speed = changes.speed || gyroSpeed()
        delete next.speed
        if (next.mode === "mouse") { next.sensitivity = speed * 8; delete next.fullDps; delete next.target }
        else { next.fullDps = Math.round(720 / (speed + 1)); next.target = "right"; delete next.sensitivity }
        set("gyro", next)
    }
    function padValue(key) {
        const p = layout[key]
        if (!p) return "none"
        return p.mode === "joystick" && p.target === "left" ? "joystick-left" : p.mode
    }
    function setPad(key, value) {
        if (value === "none") { set(key, null); return }
        if (value === "joystick-left") set(key, { mode: "joystick", target: "left" })
        else if (value === "joystick") set(key, { mode: "joystick", target: "right" })
        else set(key, { mode: value })
        // A trackpad as a mouse clicks with the trackpad.
        const click = key === "rightPad" ? "rpad_click" : key === "leftPad" ? "lpad_click" : "cpad_click"
        if (value === "mouse" && !(layout.buttons || {})[click]) setButton(click, "mouse:1")
        else if (value !== "mouse" && (layout.buttons || {})[click] === "mouse:1") setButton(click, "")
    }

    function save() {
        if (saving) return
        saving = true
        // An edited Steam layout keeps its name.
        const named = initialProfile && initialProfile.mode === "gamepad" && initialProfile.id === "game:" + gameId
        const profile = { name: named ? initialProfile.name : "Custom", mode: "gamepad", layout: layout }
        Backend.call("gamepad.setGame", { gameId: gameId, mode: "custom", customProfile: profile }, (r, err) => {
            page.saving = false
            if (err) { shell.toast(err, "bad"); return }
            shell.toast(qsTr("Saved the controls for %1").arg(gameTitle || qsTr("this game")), "good")
            if (page.onSaved) page.onSaved(r)
            page.onClose()
        })
    }

    aside: ({
        title: qsTr("Gyro, trackpads and paddles"),
        about: qsTr("What the motion sensor, trackpads and back buttons do in this game. Aiming with the right stick works in every game; aiming like a mouse is finer, in games that take a mouse."),
        note: page.engine ? qsTr("Everything else plays as the controller itself.")
                          : qsTr("These need the input engine, which is not running: they take effect once it is."),
    })

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        clip: true
        focus: true
        items: {
            const rows = [{
                text: page.saving ? qsTr("Saving…") : qsTr("Save for this game"),
                subtitle: qsTr("Apply and return"),
                action: () => page.save(),
            }]
            if (page.hasGyro) {
                rows.push({ text: qsTr("Gyro"), detail: page.label(page.gyroModes, page.gyro.mode),
                            action: () => page.pick(qsTr("Gyro"), page.gyro.mode, page.gyroModes,
                                                    v => page.setGyro({ mode: v })) })
                if (page.gyro.mode !== "off") {
                    rows.push({ text: qsTr("Gyro is on"), detail: page.label(page.gyroEnables, page.gyro.enable || "always"),
                                action: () => page.pick(qsTr("Gyro is on"), page.gyro.enable || "always", page.gyroEnables,
                                                        v => page.setGyro({ enable: v })) })
                    rows.push({ text: qsTr("Gyro speed"), detail: Format.number(page.gyroSpeed()),
                                action: () => page.setGyro({ speed: page.gyroSpeed() % 5 + 1 }) })
                    rows.push({ text: qsTr("Invert gyro up and down"), detail: page.gyro.invertY ? qsTr("On") : qsTr("Off"),
                                action: () => page.setGyro({ invertY: !page.gyro.invertY }) })
                }
            }
            if (page.touchpads >= 2) {
                rows.push({ text: qsTr("Right trackpad"), detail: page.label(page.rightPadModes, page.padValue("rightPad")),
                            action: () => page.pick(qsTr("Right trackpad"), page.padValue("rightPad"), page.rightPadModes,
                                                    v => page.setPad("rightPad", v)) })
                rows.push({ text: qsTr("Left trackpad"), detail: page.label(page.leftPadModes, page.padValue("leftPad")),
                            action: () => page.pick(qsTr("Left trackpad"), page.padValue("leftPad"), page.leftPadModes,
                                                    v => page.setPad("leftPad", v)) })
            } else if (page.touchpads === 1) {
                rows.push({ text: qsTr("Touchpad"), detail: page.label(page.rightPadModes, page.padValue("centerPad")),
                            action: () => page.pick(qsTr("Touchpad"), page.padValue("centerPad"), page.rightPadModes,
                                                    v => page.setPad("centerPad", v)) })
            }
            const paddles = page.paddles >= 4 ? ["l4", "l5", "r4", "r5"] : page.paddles >= 2 ? ["l4", "r4"] : []
            for (const name of paddles) {
                const current = (page.layout.buttons || {})[name]
                const value = typeof current === "string" ? current : ""
                rows.push({ text: name.toUpperCase(), detail: page.label(page.padButtons, value),
                            action: () => page.pick(name.toUpperCase(), value, page.padButtons,
                                                    v => page.setButton(name, v)) })
            }
            rows.push({ text: qsTr("Start over"), subtitle: qsTr("The controller as it is"),
                        action: () => { page.layout = ({}) } })
            return rows
        }
    }

    OptionsSheet { id: picker; parent: page; anchors.fill: parent; returnFocus: menu }
}
