import QtQuick
import Mudos

// Create or edit a custom Gamepad Mode profile (global under Controllers, or
// a per-game Custom remap under Game Options).
SubPage {
    id: page
    property var initialProfile: null
    property string gameId: ""         // non-empty => per-game Custom remap
    property string gameTitle: ""
    property bool isNew: false
    property var onSaved: null
    property var onClose: () => shell.pop()

    title: gameId ? qsTr("Controls: %1").arg(gameTitle || qsTr("this game"))
                  : isNew ? qsTr("New controls") : profName
    hints: editingName ? []   // the keyboard shows its own
        : [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]

    property string profId: ""
    property string profName: qsTr("My controls")
    property string leftStick: "wasd"
    property string rightStick: "mouse"
    property bool relativeMouse: true
    property int mouseSpeed: 1200
    property var bindings: ({})
    property bool editingName: false
    property bool saving: false

    onBack: function() {
        if (editingName) {
            editingName = false
            Qt.callLater(() => menu.forceActiveFocus())
            return true
        }
        onClose()
        return true
    }

    Component.onCompleted: {
        const src = initialProfile || {
            name: qsTr("My controls"),
            leftStick: "wasd",
            rightStick: "mouse",
            relativeMouse: true,
            mouseSpeed: 1200,
            bindings: {
                a: "key:space", b: "key:Control_L", x: "key:r", y: "key:e",
                lb: "key:Shift_L", rb: "key:Tab", lt: "mouse:3", rt: "mouse:1",
                l3: "key:Shift_L", r3: "mouse:2", start: "key:Escape", select: "key:m",
                up: "key:Up", down: "key:Down", left: "key:Left", right: "key:Right",
            },
        }
        profId = src.id || ""
        profName = src.name || qsTr("My controls")
        leftStick = src.leftStick || "wasd"
        rightStick = src.rightStick || "mouse"
        relativeMouse = src.relativeMouse !== undefined ? !!src.relativeMouse : true
        mouseSpeed = src.mouseSpeed || 1200
        bindings = Object.assign({}, src.bindings || {})
        menu.forceActiveFocus()
    }

    readonly property var stickChoices: [
        { value: "wasd", text: qsTr("W A S D keys (walk)") },
        { value: "mouse", text: qsTr("Mouse") },
        { value: "arrows", text: qsTr("Arrow keys") },
        { value: "scroll", text: qsTr("Mouse wheel") },
        { value: "none", text: qsTr("Nothing") },
    ]
    function stickLabel(v) {
        const hit = stickChoices.find(c => c.value === v)
        return hit ? hit.text : v
    }

    readonly property var bindingChoices: [
        { value: "", text: qsTr("Nothing") },
        { value: "mouse:1", text: qsTr("Left mouse button") },
        { value: "mouse:3", text: qsTr("Right mouse button") },
        { value: "mouse:2", text: qsTr("Middle mouse button") },
        { value: "mouse:4", text: qsTr("Mouse wheel up") },
        { value: "mouse:5", text: qsTr("Mouse wheel down") },
        { value: "key:space", text: qsTr("Space") },
        { value: "key:Return", text: qsTr("Enter") },
        { value: "key:Escape", text: qsTr("Escape") },
        { value: "key:Tab", text: qsTr("Tab") },
        { value: "key:BackSpace", text: qsTr("Backspace") },
        { value: "key:Shift_L", text: qsTr("Left Shift") },
        { value: "key:Control_L", text: qsTr("Left Ctrl") },
        { value: "key:Alt_L", text: qsTr("Left Alt") },
        { value: "key:e", text: qsTr("E (Interact)") },
        { value: "key:f", text: qsTr("F (Use)") },
        { value: "key:r", text: qsTr("R (Reload)") },
        { value: "key:q", text: "Q" },
        { value: "key:g", text: "G" },
        { value: "key:c", text: qsTr("C (Crouch)") },
        { value: "key:v", text: "V" },
        { value: "key:m", text: qsTr("M (Map)") },
        { value: "key:i", text: qsTr("I (Inventory)") },
        { value: "key:j", text: "J" },
        { value: "key:b", text: "B" },
        { value: "key:t", text: "T" },
        { value: "key:w", text: "W" },
        { value: "key:a", text: "A" },
        { value: "key:s", text: "S" },
        { value: "key:d", text: "D" },
        { value: "key:1", text: "1" },
        { value: "key:2", text: "2" },
        { value: "key:3", text: "3" },
        { value: "key:4", text: "4" },
        { value: "key:5", text: "5" },
        { value: "key:6", text: "6" },
        { value: "key:Up", text: qsTr("Up Arrow") },
        { value: "key:Down", text: qsTr("Down Arrow") },
        { value: "key:Left", text: qsTr("Left Arrow") },
        { value: "key:Right", text: qsTr("Right Arrow") },
        { value: "key:F1", text: "F1" },
        { value: "key:F5", text: qsTr("F5 (Quicksave)") },
        { value: "key:F9", text: qsTr("F9 (Quickload)") },
    ]
    function bindingLabel(v) {
        if (!v) return qsTr("Nothing")
        const hit = bindingChoices.find(c => c.value === v)
        return hit ? hit.text : v.replace(/^(key|mouse):/, "")
    }

    readonly property var buttonSpecs: [
        { id: "a", name: qsTr("%1 button").arg("A") },
        { id: "b", name: qsTr("%1 button").arg("B") },
        { id: "x", name: qsTr("%1 button").arg("X") },
        { id: "y", name: qsTr("%1 button").arg("Y") },
        { id: "lb", name: qsTr("LB, top left") },
        { id: "rb", name: qsTr("RB, top right") },
        { id: "lt", name: qsTr("LT, left trigger") },
        { id: "rt", name: qsTr("RT, right trigger") },
        { id: "l3", name: qsTr("Left stick, pressed in") },
        { id: "r3", name: qsTr("Right stick, pressed in") },
        { id: "start", name: qsTr("Menu button") },
        { id: "select", name: qsTr("View button") },
        { id: "up", name: qsTr("D-pad up") },
        { id: "down", name: qsTr("D-pad down") },
        { id: "left", name: qsTr("D-pad left") },
        { id: "right", name: qsTr("D-pad right") },
    ]

    function buildPayload() {
        return {
            id: profId,
            name: profName.trim() || qsTr("My controls"),
            mode: "kbm",
            leftStick: leftStick,
            rightStick: rightStick,
            relativeMouse: relativeMouse,
            mouseSpeed: mouseSpeed,
            bindings: bindings,
        }
    }

    function save() {
        if (saving) return
        saving = true
        const payload = buildPayload()
        if (gameId) {
            Backend.call("gamepad.setGame", { gameId: gameId, mode: "custom", customProfile: payload }, (r, err) => {
                page.saving = false
                if (err) { shell.toast(err, "bad"); return }
                shell.toast(qsTr("Controls saved for %1").arg(gameTitle || qsTr("this game")), "good")
                if (page.onSaved) page.onSaved(r)
                page.onClose()
            })
        } else {
            Backend.call("gamepad.saveProfile", { profile: payload }, (r, err) => {
                page.saving = false
                if (err) { shell.toast(err, "bad"); return }
                shell.toast(qsTr("%1 saved").arg(payload.name), "good")
                if (page.onSaved) page.onSaved(r)
                page.onClose()
            })
        }
    }

    function pickBinding(btnId, btnName) {
        picker.title = btnName
        picker.choose({
            label: btnName,
            current: bindings[btnId] || "",
            choices: bindingChoices,
            pick: (val) => {
                const next = Object.assign({}, bindings)
                next[btnId] = val
                bindings = next
            },
        })
    }

    aside: editingName ? null : ({
        title: qsTr("Your own controls"),
        about: qsTr("For games made for a keyboard and mouse. Choose what each button on your controller does, then Save."),
        note: page.gameId ? "" : qsTr("To use them, press Guide during a game."),
    })

    MenuList {
        id: menu
        visible: !page.editingName
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: {
            const rows = []
            rows.push({
                text: qsTr("Save"), busy: page.saving ? qsTr("Saving…") : "",
                action: () => page.save(),
            })
            if (!page.gameId) {
                rows.push({
                    text: qsTr("Name"),
                    detail: page.profName,
                    action: () => { page.editingName = true; Qt.callLater(() => nameKb.forceActiveFocus()) },
                })
            }
            rows.push({
                text: qsTr("Left stick"),
                detail: page.stickLabel(page.leftStick),
                action: () => {
                    picker.title = qsTr("Left stick")
                    picker.choose({ label: qsTr("Left stick"), current: page.leftStick, choices: page.stickChoices,
                                    pick: (v) => { page.leftStick = v } })
                },
            })
            rows.push({
                text: qsTr("Right stick"),
                detail: page.stickLabel(page.rightStick),
                action: () => {
                    picker.title = qsTr("Right stick")
                    picker.choose({ label: qsTr("Right stick"), current: page.rightStick, choices: page.stickChoices,
                                    pick: (v) => { page.rightStick = v } })
                },
            })
            rows.push({
                text: qsTr("The mouse stick"),
                detail: page.relativeMouse ? qsTr("Looks around") : qsTr("Moves a pointer"),
                action: () => { page.relativeMouse = !page.relativeMouse },
            })
            rows.push({
                text: qsTr("Mouse speed"),
                detail: qsTr("%1%").arg(Format.number(page.mouseSpeed / 12)),
                action: () => {
                    const speeds = [600, 900, 1200, 1500, 1800, 2200, 2600]
                    const idx = speeds.indexOf(page.mouseSpeed)
                    page.mouseSpeed = speeds[(idx + 1) % speeds.length]
                },
            })
            for (const b of page.buttonSpecs) {
                const bid = b.id, bname = b.name
                rows.push({
                    text: bname,
                    detail: page.bindingLabel(page.bindings[bid] || ""),
                    action: () => page.pickBinding(bid, bname),
                })
            }
            if (!page.gameId && !page.isNew && page.profId) {
                rows.push({
                    text: qsTr("Delete"), busy: Busy.text("profile:" + page.profId),
                    danger: true,
                    action: () => confirm.ask(qsTr("Delete %1?").arg(page.profName),
                                              qsTr("Games that use these controls go back to the plain controller."),
                                              qsTr("Delete"), () => {
                        Busy.run("profile:" + page.profId, qsTr("Deleting…"), "gamepad.deleteProfile", { id: page.profId },
                                 () => { shell.toast(qsTr("Deleted"), "good"); shell.pop(page) })
                    }),
                })
            }
            return rows
        }
    }

    // Inline rename keyboard
    Column {
        visible: page.editingName
        anchors { left: parent.left; top: parent.top }
        width: 960
        spacing: 24
        Text {
            text: qsTr("Name")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        Rectangle {
            width: parent.width; height: 74
            radius: Theme.radius
            color: Theme.surface
            border.color: Theme.accent; border.width: 2
            Text {
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 20 }
                text: page.profName || qsTr("My controls")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
            }
        }
        OnScreenKeyboard {
            id: nameKb
            width: parent.width
            onTyped: (ch) => { if (page.profName.length < 36) page.profName += ch }
            onBackspace: { page.profName = page.profName.slice(0, -1) }
            onEnter: { page.editingName = false; Qt.callLater(() => menu.forceActiveFocus()) }
            onClosed: { page.editingName = false; Qt.callLater(() => menu.forceActiveFocus()) }
        }
    }

    OptionsSheet { id: picker; parent: page; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
