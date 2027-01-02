import QtQuick
import Mudos

// Per-game gamepad remapper: buttons, triggers, sticks, turbo, plus gyro,
// trackpads and back paddles (played by the input engine: inputd/src/layout.rs).
// Each change applies at once so it can be tried in-game straight away; saved
// as the game's own controls in gamepad mode, keeping whatever else the layout
// holds (e.g. a Steam layout's layers or sets).
SubPage {
    id: page
    property string gameId: ""
    property string gameTitle: ""
    property var initialProfile: null
    property string section: "all"   // "buttons", "extras", or "all"
    property var onClose: () => shell.pop()
    property bool rowsOnly: false         // another list draws its rows (ControlRows)
    property bool keepsType: false        // only for the input type used just now (gamepad.setGame)
    property Item pickedFrom: null        // that list
    property Item pickerHost: null
    property var onSaved: null
    zone: "installed"
    pane: null

    readonly property bool showButtons: section === "buttons" || section === "all"
    readonly property bool showExtras: section === "extras" || section === "all"

    title: section === "extras"
           ? qsTr("Gyro, trackpads and paddles")
           : qsTr("Remap gamepad")
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Done") }]
    onBack: function() { finish(); return true }

    property var layout: ({})
    property bool saving: false
    property bool ready: false
    property bool pending: false
    // Applied a moment after each change (several quick ones are one save).
    onLayoutChanged: if (ready) applyTimer.restart()
    Timer { id: applyTimer; interval: 250; onTriggered: page.save() }

    function finish() {
        if (applyTimer.running) {
            applyTimer.stop()
            save()
        }
        onClose()
    }

    // What the connected pads have (the input engine tells; without it, all).
    readonly property var pads: Gamepad.controllers.slice()
    readonly property bool engine: pads.some(p => p.gyro !== undefined)
    readonly property bool hasGyro: !engine || pads.some(p => p.gyro)
    readonly property int touchpads: engine ? Math.max(0, ...pads.map(p => p.touchpads || 0)) : 2
    readonly property int paddles: engine ? Math.max(0, ...pads.map(p => p.paddles || 0)) : 4

    Component.onCompleted: {
        const src = initialProfile && initialProfile.mode === "gamepad" ? (initialProfile.layout || {}) : {}
        layout = JSON.parse(JSON.stringify(src))
        ready = true
        if (!rowsOnly) menu.forceActiveFocus()
    }
    // What the game uses changed elsewhere (a layout applied, another type).
    function take(profile) {
        initialProfile = profile
        if (!ready || saving || pending || applyTimer.running) return
        const next = profile && profile.mode === "gamepad" && profile.layout || {}
        if (JSON.stringify(next) === JSON.stringify(layout)) return
        ready = false
        layout = JSON.parse(JSON.stringify(next))
        ready = true
    }
    Component.onDestruction: if (rowsOnly && applyTimer.running) save()

    function set(key, value) {
        const next = Object.assign({}, layout)
        if (value === null) delete next[key]
        else next[key] = value
        layout = next
    }
    function setButton(name, value) {
        const buttons = Object.assign({}, layout.buttons || {})
        if (value === undefined || value === null || value === "") delete buttons[name]
        else buttons[name] = value
        set("buttons", Object.keys(buttons).length ? buttons : null)
    }

    readonly property var standardButtons: [
        "a", "b", "x", "y", "lb", "rb", "lt", "rt",
        "up", "down", "left", "right", "l3", "r3", "start", "select",
    ]
    readonly property var paddleButtons: ["l4", "l5", "l6", "r4", "r5", "r6", "lpad_click", "rpad_click", "cpad_click"]

    function buttonName(id) {
        if (id === "up") return qsTr("D-pad up")
        if (id === "down") return qsTr("D-pad down")
        if (id === "left") return qsTr("D-pad left")
        if (id === "right") return qsTr("D-pad right")
        if (id === "l3") return qsTr("Left stick click")
        if (id === "r3") return qsTr("Right stick click")
        return Buttons.padLabel(id) || id.toUpperCase()
    }

    function outputLabel(value) {
        if (value === undefined || value === null || value === "") return qsTr("Nothing")
        if (typeof value === "string") {
            if (value.startsWith("pad:")) return buttonName(value.slice(4))
            if (value === "mouse:1") return qsTr("Left click")
            if (value === "mouse:3") return qsTr("Right click")
            if (value.startsWith("key:")) return keyText(value)
        }
        return qsTr("Custom")
    }

    function buttonDetail(id, isPaddle) {
        const v = (layout.buttons || {})[id]
        if (v === undefined) return isPaddle ? qsTr("Nothing") : qsTr("Default")
        if (Array.isArray(v) && v.length === 0) return qsTr("Nothing")
        if (typeof v === "string") return outputLabel(v)
        if (v && typeof v === "object" && !Array.isArray(v) && typeof v.press === "string" && v.turbo)
            return qsTr("%1 (turbo)").arg(outputLabel(v.press))
        return qsTr("Custom")
    }

    function buttonCurrent(id, isPaddle) {
        const v = (layout.buttons || {})[id]
        if (v === undefined) return isPaddle ? "" : "__default__"
        if (Array.isArray(v) && v.length === 0) return isPaddle ? "" : "__none__"
        if (typeof v === "string") return v
        if (v && typeof v === "object" && !Array.isArray(v) && typeof v.press === "string" && v.turbo)
            return "turbo…"
        return ""
    }

    function padTargetChoices() {
        return standardButtons.map(id => ({ value: "pad:" + id, text: buttonName(id) }))
    }

    function buttonChoicesFor(id, isTrigger) {
        const list = [
            { value: "__default__", text: qsTr("Default (%1)").arg(buttonName(id)) },
            { value: "__none__", text: qsTr("Nothing (disable)") },
        ].concat(padTargetChoices())
        if (!isTrigger)
            list.push({ value: "turbo…", text: qsTr("Turbo (rapid fire)…") })
        list.push({ value: "mouse:1", text: qsTr("Left click") })
        list.push({ value: "mouse:3", text: qsTr("Right click") })
        list.push({ value: "key…", text: qsTr("Keyboard key or combination…") })
        return list
    }

    function triggerValue(id) {
        const key = id === "lt" ? "leftTrigger" : "rightTrigger"
        const selfSide = id === "lt" ? "left" : "right"
        const t = layout[key]
        if (!t) return "__default__"
        if (t.mode === "none") return "__none__"
        if (t.mode === "trigger") {
            const target = t.target || selfSide
            if (target === selfSide) return "__default__"
            return target === "right" ? "pad:rt" : "pad:lt"
        }
        if (t.mode === "button") {
            if (typeof t.soft === "string") return t.soft
            if (typeof t.full === "string") return t.full
            return "__custom__"
        }
        return "__custom__"
    }

    function triggerDetail(id) {
        const val = triggerValue(id)
        if (val === "__default__") return qsTr("Default")
        if (val === "__none__") return qsTr("Nothing")
        if (val === "__custom__") return qsTr("Custom")
        return outputLabel(val)
    }

    function setTrigger(id, val) {
        const key = id === "lt" ? "leftTrigger" : "rightTrigger"
        const next = Object.assign({}, layout)
        // Clear any stale digital override for the trigger to avoid double-firing.
        if (next.buttons && next.buttons[id] !== undefined) {
            const buttons = Object.assign({}, next.buttons)
            delete buttons[id]
            if (Object.keys(buttons).length) next.buttons = buttons
            else delete next.buttons
        }
        if (val === "__default__" || val === "pad:" + id) {
            delete next[key]
        } else if (val === "__none__") {
            next[key] = { mode: "none" }
        } else if (id === "lt" && val === "pad:rt") {
            next[key] = { mode: "trigger", target: "right" }
        } else if (id === "rt" && val === "pad:lt") {
            next[key] = { mode: "trigger", target: "left" }
        } else {
            next[key] = { mode: "button", soft: val, threshold: 0.45 }
        }
        layout = next
    }

    function applyButtonChoice(id, val) {
        if (val === "__default__" || val === "pad:" + id) {
            setButton(id, "")
        } else if (val === "__none__") {
            setButton(id, [])
        } else if (val === "turbo…") {
            Qt.callLater(() => pickTurbo(buttonName(id), target => setButton(id, { press: target, turbo: 80 })))
        } else if (val === "key…") {
            Qt.callLater(() => pickKey(buttonName(id), k => setButton(id, k)))
        } else {
            setButton(id, val)
        }
    }

    function pickTurbo(labelText, apply) {
        pick(qsTr("%1: turbo button").arg(labelText), "", padTargetChoices(), apply)
    }

    function label(choices, value) {
        const hit = choices.find(c => c.value === value)
        if (hit) return hit.text
        if (typeof value === "string" && value.startsWith("key:")) return keyText(value)
        return qsTr("Custom")
    }
    // A key or combination ("key:Control_L+s") as the player reads it.
    readonly property var keyNames: ({ Control_L: qsTr("Ctrl"), Shift_L: qsTr("Shift"), Alt_L: qsTr("Alt"),
        Super_L: qsTr("Super"), space: qsTr("Space"), Return: qsTr("Enter"), Escape: qsTr("Esc"), Tab: qsTr("Tab"),
        BackSpace: qsTr("Backspace"), Delete: qsTr("Delete"), Home: qsTr("Home"), End: qsTr("End"),
        Prior: qsTr("Page Up"), Next: qsTr("Page Down"), Up: "↑", Down: "↓", Left: "←", Right: "→",
        minus: "-", equal: "=", comma: ",", period: ".", slash: "/" })
    function keyText(value) {
        return value.slice(4).split("+").map(k => keyNames[k] || (k.length === 1 ? k.toUpperCase() : k)).join(" + ")
    }
    // A keyboard key for a button: a modifier first (or none), then the key.
    readonly property var modifiers: [
        { value: "", text: qsTr("No modifier") }, { value: "Control_L", text: qsTr("Ctrl") },
        { value: "Shift_L", text: qsTr("Shift") }, { value: "Alt_L", text: qsTr("Alt") },
        { value: "Control_L+Shift_L", text: qsTr("Ctrl + Shift") }, { value: "Control_L+Alt_L", text: qsTr("Ctrl + Alt") },
    ]
    readonly property var keys: {
        const out = []
        for (const k of ["space", "Return", "Escape", "Tab", "BackSpace", "Up", "Down", "Left", "Right",
                         "Shift_L", "Control_L", "Alt_L"])
            out.push({ value: k, text: keyNames[k] })
        for (const c of "abcdefghijklmnopqrstuvwxyz") out.push({ value: c, text: c.toUpperCase() })
        for (const d of "1234567890") out.push({ value: d, text: d })
        for (let f = 1; f <= 12; ++f) out.push({ value: "F" + f, text: "F" + f })
        for (const k of ["Delete", "Home", "End", "Prior", "Next", "minus", "equal", "comma", "period", "slash"])
            out.push({ value: k, text: keyNames[k] })
        return out
    }
    function pickKey(title, apply) {
        pick(qsTr("%1: modifier").arg(title), "", modifiers, mod => Qt.callLater(() =>
            pick(qsTr("%1: key").arg(title), "", keys, key => {
                const parts = (mod ? mod.split("+") : []).filter(m => m !== key).concat([key])
                apply("key:" + parts.join("+"))
            })))
    }
    function pick(title, current, choices, apply) {
        picker.title = title
        picker.choose({ label: title, current: current, choices: choices, pick: apply })
    }

    readonly property var leftStickChoices: [
        { value: "default", text: qsTr("Default (Left stick)") },
        { value: "dpad", text: qsTr("D-pad") },
        { value: "swap", text: qsTr("Right stick") },
        { value: "invertY", text: qsTr("Left stick (invert Y)") },
        { value: "none", text: qsTr("Nothing (disable)") },
    ]
    readonly property var rightStickChoices: [
        { value: "default", text: qsTr("Default (Right stick)") },
        { value: "invertY", text: qsTr("Right stick (invert Y)") },
        { value: "swap", text: qsTr("Left stick") },
        { value: "dpad", text: qsTr("D-pad") },
        { value: "mouse", text: qsTr("Mouse") },
        { value: "none", text: qsTr("Nothing (disable)") },
    ]
    function stickValue(isLeft) {
        const s = layout[isLeft ? "leftStick" : "rightStick"]
        if (!s) return "default"
        if (s.mode === "none") return "none"
        if (s.mode === "dpad") return "dpad"
        if (s.mode === "mouse" && !isLeft) return "mouse"
        if (s.mode === "joystick") {
            const selfSide = isLeft ? "left" : "right"
            const target = s.target || selfSide
            if (target !== selfSide) return "swap"
            if (s.invertY) return "invertY"
            return "default"
        }
        return "custom"
    }
    function setStick(isLeft, val) {
        const key = isLeft ? "leftStick" : "rightStick"
        const selfSide = isLeft ? "left" : "right"
        const otherSide = isLeft ? "right" : "left"
        if (val === "default") set(key, null)
        else if (val === "dpad") set(key, { mode: "dpad" })
        else if (val === "swap") set(key, { mode: "joystick", target: otherSide })
        else if (val === "invertY") set(key, { mode: "joystick", target: selfSide, invertY: true })
        else if (val === "mouse") set(key, { mode: "mouse", speed: 1200 })
        else if (val === "none") set(key, { mode: "none" })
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
    readonly property var paddleTargets: [
        { value: "", text: qsTr("Nothing") },
    ].concat(padTargetChoices()).concat([
        { value: "turbo…", text: qsTr("Turbo (rapid fire)…") },
        { value: "mouse:1", text: qsTr("Left click") },
        { value: "mouse:3", text: qsTr("Right click") },
        { value: "key…", text: qsTr("Keyboard key or combination…") },
    ])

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

    function resetSection(section) {
        if (section === "all") {
            page.layout = ({})
            return
        }
        const next = Object.assign({}, layout)
        const buttons = Object.assign({}, next.buttons || {})
        if (section === "buttons") {
            delete next.leftStick
            delete next.rightStick
            delete next.leftTrigger
            delete next.rightTrigger
            for (const b of standardButtons) delete buttons[b]
        } else {
            delete next.gyro
            delete next.leftPad
            delete next.rightPad
            delete next.centerPad
            for (const b of paddleButtons) delete buttons[b]
        }
        if (Object.keys(buttons).length) next.buttons = buttons
        else delete next.buttons
        page.layout = next
    }

    function save() {
        if (saving) { pending = true; return }
        saving = true
        // Preserve a Steam layout's own name.
        const named = initialProfile && initialProfile.mode === "gamepad" && initialProfile.id === "game:" + gameId
                      && initialProfile.name && initialProfile.name !== "Custom" && initialProfile.name !== "Custom gamepad"
        const profile = { name: named ? initialProfile.name : qsTr("Custom gamepad"), mode: "gamepad", layout: layout }
        Backend.call("gamepad.setGame", { gameId: gameId, mode: "custom", customProfile: profile, keepType: keepsType }, (r, err) => {
            page.saving = false
            if (err) { shell.toast(err, "bad"); return }
            if (page.onSaved) page.onSaved(r)   // the game plays it from now
            if (page.pending) { page.pending = false; page.save() }
        })
    }

    aside: menu.selected && menu.selected.panel || ({})
    readonly property string gameName: page.gameTitle || (Backend.games.get(page.gameId) || {}).title || qsTr("this game")
    // One row: what it is, and what it can do beside it. `choices`: [{value, text}].
    function row(name, about, current, choices, apply) {
        return { text: name, panel: { title: name, about: about, options: choices, current: current, pick: apply, note: page.trouble } }
    }
    // Nothing here is played without a controller, or the service that reads it.
    readonly property string trouble: !pads.length ? qsTr("Connect a controller to use these.")
        : !engine ? qsTr("Controls aren't working. Restart the console.") : ""
    // A button: as it is, another one, a key, a mouse button or nothing. Which
    // one is a step further, in a list of its own.
    function buttonRow(name, about, now, plain, isTrigger, apply) {
        const kind = now === plain ? plain : now === "__none__" ? "__none__" : now === "turbo…" || String(now).startsWith("pad:") ? "pad"
                   : String(now).startsWith("key:") ? "key" : String(now).startsWith("mouse:") ? "mouse" : ""
        const said = k => kind === k && now !== "turbo…" ? outputLabel(now) : kind === k ? qsTr("Turbo") : ""
        const rows = plain === "__default__" ? [{ text: qsTr("Default"), value: plain }] : []
        return row(name, about, kind, rows.concat([
            { text: qsTr("Another button"), value: "pad", detail: said("pad"),
              action: () => page.pick(name, now, padTargetChoices().concat(isTrigger ? [] : [{ value: "turbo…", text: qsTr("Turbo (rapid fire)…") }]), apply) },
            { text: qsTr("Keyboard key"), value: "key", detail: said("key"), action: () => apply("key…") },
            { text: qsTr("Mouse button"), value: "mouse", detail: said("mouse"),
              action: () => page.pick(name, now, [{ value: "mouse:1", text: qsTr("Left click") }, { value: "mouse:3", text: qsTr("Right click") }], apply) },
            { text: qsTr("Nothing"), value: plain === "__default__" ? "__none__" : plain }]), apply)
    }

    readonly property var buttonRows: {
        const rows = []
        for (const id of page.standardButtons) {
            const isTrigger = (id === "lt" || id === "rt")
            const name = page.buttonName(id)
            rows.push(page.buttonRow(name, qsTr("What this button does in %1.").arg(page.gameName),
                                     isTrigger ? page.triggerValue(id) : page.buttonCurrent(id, false), "__default__", isTrigger, v => {
                if (!isTrigger) page.applyButtonChoice(id, v)
                else if (v === "key…") Qt.callLater(() => page.pickKey(name, k => page.setTrigger(id, k)))
                else page.setTrigger(id, v)
            }))
        }
        rows.push({ heading: qsTr("Sticks") })
        const stick = qsTr("What this stick does in %1.").arg(page.gameName)
        rows.push(page.row(qsTr("Left stick"), stick, page.stickValue(true), page.leftStickChoices, v => page.setStick(true, v)))
        rows.push(page.row(qsTr("Right stick"), stick, page.stickValue(false), page.rightStickChoices, v => page.setStick(false, v)))
        rows.push({ key: "reset", text: qsTr("Reset buttons and sticks"), action: () => page.resetSection("buttons") })
        return rows
    }
    readonly property var extraRows: {
        const rows = []
        if (page.hasGyro) {
            const about = qsTr("What moving the controller does in %1.").arg(page.gameName)
            rows.push({ heading: qsTr("Gyro") })
            rows.push(page.row(qsTr("Gyro"), about, page.gyro.mode, page.gyroModes, v => page.setGyro({ mode: v })))
            if (page.gyro.mode !== "off") {
                rows.push(page.row(qsTr("Gyro is on"), "", page.gyro.enable || "always", page.gyroEnables, v => page.setGyro({ enable: v })))
                rows.push(page.row(qsTr("Gyro speed"), "", page.gyroSpeed(), [1, 2, 3, 4, 5].map(n => ({ value: n, text: Format.number(n) })),
                                   v => page.setGyro({ speed: v })))
                rows.push(page.row(qsTr("Invert gyro up and down"), "", !!page.gyro.invertY,
                                   [{ value: true, text: qsTr("On") }, { value: false, text: qsTr("Off") }], v => page.setGyro({ invertY: v })))
            }
        }
        if (page.touchpads > 0) {
            const about = qsTr("What this trackpad does in %1.").arg(page.gameName)
            rows.push({ heading: qsTr("Trackpads") })
            if (page.touchpads >= 2) {
                rows.push(page.row(qsTr("Right trackpad"), about, page.padValue("rightPad"), page.rightPadModes, v => page.setPad("rightPad", v)))
                rows.push(page.row(qsTr("Left trackpad"), about, page.padValue("leftPad"), page.leftPadModes, v => page.setPad("leftPad", v)))
            } else {
                rows.push(page.row(qsTr("Touchpad"), about, page.padValue("centerPad"), page.rightPadModes, v => page.setPad("centerPad", v)))
            }
        }
        const paddles = page.paddles >= 4 ? ["l4", "l5", "r4", "r5"] : page.paddles >= 2 ? ["l4", "r4"] : []
        if (paddles.length) {
            rows.push({ heading: qsTr("Back paddles") })
            for (const id of paddles) {
                const name = id.toUpperCase()
                rows.push(page.buttonRow(name, qsTr("What this button does in %1.").arg(page.gameName), page.buttonCurrent(id, true), "", false, v => {
                    if (v === "turbo…") Qt.callLater(() => page.pickTurbo(name, target => page.setButton(id, { press: target, turbo: 80 })))
                    else if (v === "key…") Qt.callLater(() => page.pickKey(name, k => page.setButton(id, k)))
                    else page.setButton(id, v)
                }))
            }
        }
        rows.push({ key: "reset", text: qsTr("Reset gyro, trackpads and paddles"), action: () => page.resetSection("extras") })
        return rows
    }

    readonly property var done: [{ text: qsTr("Done"), action: () => page.finish() }]

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: page.rowsOnly ? [] : page.section === "buttons" ? page.buttonRows.concat(page.done) : page.section === "extras" ? page.extraRows.concat(page.done)
             : page.buttonRows.filter(r => r.key !== "reset").concat(page.extraRows.filter(r => r.key !== "reset"),
                                      [{ text: qsTr("Reset all to default"), action: () => page.resetSection("all") }], page.done)
    }

    OptionsSheet { id: picker; parent: page.pickerHost || page; anchors.fill: parent; returnFocus: page.pickedFrom || menu }
}
