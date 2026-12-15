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

    title: gameId ? ("Custom Controls · " + (gameTitle || "Game"))
                  : (isNew ? "New Gamepad Profile" : ("Edit Profile · " + profName))
    hints: editingName
        ? [{ button: "a", text: "Type" }, { button: "x", text: "Delete" }, { button: "b", text: "Done" }]
        : [{ button: "a", text: "Change" }, { button: "b", text: "Back" }]

    property string profId: ""
    property string profName: "Custom Profile"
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
            name: "Custom Profile",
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
        profName = src.name || "Custom Profile"
        leftStick = src.leftStick || "wasd"
        rightStick = src.rightStick || "mouse"
        relativeMouse = src.relativeMouse !== undefined ? !!src.relativeMouse : true
        mouseSpeed = src.mouseSpeed || 1200
        bindings = Object.assign({}, src.bindings || {})
        menu.forceActiveFocus()
    }

    readonly property var stickChoices: [
        { value: "wasd", text: "WASD (movement)" },
        { value: "mouse", text: "Mouse (look / pointer)" },
        { value: "arrows", text: "Arrow keys" },
        { value: "scroll", text: "Mouse wheel scroll" },
        { value: "none", text: "Disabled" },
    ]
    function stickLabel(v) {
        const hit = stickChoices.find(c => c.value === v)
        return hit ? hit.text : v
    }

    readonly property var bindingChoices: [
        { value: "", text: "Unbound" },
        { value: "mouse:1", text: "Left Click (LMB)" },
        { value: "mouse:3", text: "Right Click (RMB)" },
        { value: "mouse:2", text: "Middle Click (MMB)" },
        { value: "mouse:4", text: "Scroll Up" },
        { value: "mouse:5", text: "Scroll Down" },
        { value: "key:space", text: "Space" },
        { value: "key:Return", text: "Enter" },
        { value: "key:Escape", text: "Escape" },
        { value: "key:Tab", text: "Tab" },
        { value: "key:BackSpace", text: "Backspace" },
        { value: "key:Shift_L", text: "Left Shift" },
        { value: "key:Control_L", text: "Left Ctrl" },
        { value: "key:Alt_L", text: "Left Alt" },
        { value: "key:e", text: "E (Interact)" },
        { value: "key:f", text: "F (Use)" },
        { value: "key:r", text: "R (Reload)" },
        { value: "key:q", text: "Q" },
        { value: "key:g", text: "G" },
        { value: "key:c", text: "C (Crouch)" },
        { value: "key:v", text: "V" },
        { value: "key:m", text: "M (Map)" },
        { value: "key:i", text: "I (Inventory)" },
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
        { value: "key:Up", text: "Up Arrow" },
        { value: "key:Down", text: "Down Arrow" },
        { value: "key:Left", text: "Left Arrow" },
        { value: "key:Right", text: "Right Arrow" },
        { value: "key:F1", text: "F1" },
        { value: "key:F5", text: "F5 (Quicksave)" },
        { value: "key:F9", text: "F9 (Quickload)" },
    ]
    function bindingLabel(v) {
        if (!v) return "Unbound"
        const hit = bindingChoices.find(c => c.value === v)
        return hit ? hit.text : v.replace(/^(key|mouse):/, "")
    }

    readonly property var buttonSpecs: [
        { id: "a", name: "A Button" },
        { id: "b", name: "B Button" },
        { id: "x", name: "X Button" },
        { id: "y", name: "Y Button" },
        { id: "lb", name: "LB (Left Bumper)" },
        { id: "rb", name: "RB (Right Bumper)" },
        { id: "lt", name: "LT (Left Trigger)" },
        { id: "rt", name: "RT (Right Trigger)" },
        { id: "l3", name: "L3 (Left Stick Click)" },
        { id: "r3", name: "R3 (Right Stick Click)" },
        { id: "start", name: "Start / Menu" },
        { id: "select", name: "Select / View" },
        { id: "up", name: "D-Pad Up" },
        { id: "down", name: "D-Pad Down" },
        { id: "left", name: "D-Pad Left" },
        { id: "right", name: "D-Pad Right" },
    ]

    function buildPayload() {
        return {
            id: profId,
            name: profName.trim() || "Custom Profile",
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
                shell.toast("Saved custom controls for " + (gameTitle || "game"), "good")
                if (page.onSaved) page.onSaved(r)
                page.onClose()
            })
        } else {
            Backend.call("gamepad.saveProfile", { profile: payload }, (r, err) => {
                page.saving = false
                if (err) { shell.toast(err, "bad"); return }
                shell.toast("Saved profile: " + payload.name, "good")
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

    aside: ({
        title: gameId ? "Per-Game Custom Remap" : profName,
        about: "Emulates keyboard and mouse inputs from your controller. Switch profiles anytime via Guide › Gamepad mode.",
        facts: [
            { label: "Left stick", value: stickLabel(leftStick) },
            { label: "Right stick", value: stickLabel(rightStick) },
            { label: "Mouse style", value: relativeMouse ? "Relative (3D look)" : "Cursor (pointer)" },
            { label: "Sensitivity", value: Math.round(mouseSpeed / 12) + "%" },
        ],
        note: "Scroll down to remap every button, then select Save profile.",
    })

    MenuList {
        id: menu
        visible: !page.editingName
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        clip: true
        focus: true
        items: {
            const rows = []
            rows.push({
                text: page.saving ? "Saving…" : (page.gameId ? "Save custom controls" : "Save profile"),
                subtitle: "Apply and return",
                detail: "Save",
                action: () => page.save(),
            })
            if (!page.gameId) {
                rows.push({
                    text: "Profile name",
                    detail: page.profName,
                    action: () => { page.editingName = true; Qt.callLater(() => nameKb.forceActiveFocus()) },
                })
            }
            rows.push({
                text: "Left stick",
                detail: page.stickLabel(page.leftStick),
                action: () => {
                    picker.title = "Left stick"
                    picker.choose({ label: "Left stick", current: page.leftStick, choices: page.stickChoices,
                                    pick: (v) => { page.leftStick = v } })
                },
            })
            rows.push({
                text: "Right stick",
                detail: page.stickLabel(page.rightStick),
                action: () => {
                    picker.title = "Right stick"
                    picker.choose({ label: "Right stick", current: page.rightStick, choices: page.stickChoices,
                                    pick: (v) => { page.rightStick = v } })
                },
            })
            rows.push({
                text: "Mouse movement style",
                subtitle: page.relativeMouse ? "Relative deltas (best for 3D cameras & FPS)" : "Absolute cursor movement (best for menus & strategy)",
                detail: page.relativeMouse ? "Relative" : "Cursor",
                action: () => { page.relativeMouse = !page.relativeMouse },
            })
            rows.push({
                text: "Mouse sensitivity",
                detail: Math.round(page.mouseSpeed / 12) + "%",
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
                    text: "Delete profile",
                    danger: true,
                    action: () => confirm.ask("Delete " + page.profName + "?",
                                              "Games using this profile will return to default Gamepad mode.",
                                              "Delete", () => {
                        Backend.call("gamepad.deleteProfile", { id: page.profId }, (r, err) => {
                            if (err) shell.toast(err, "bad")
                            else { shell.toast("Profile deleted", "good"); shell.pop() }
                        })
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
            text: "Profile name"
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
                text: page.profName || "Custom Profile"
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
