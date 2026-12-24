import QtQuick
import Mudos

// A short sign-in form (e.g. a server address and a pairing code), filled in
// with the on-screen keyboard. A on a field edits it; "Sign in" submits.
FocusScope {
    id: root
    // [{id, label, kind ("secret" shows only its end), value, saved, savedText}]. `saved`:
    // the console already has one (never sent here); shown masked, and kept
    // unless a new one is typed.
    property var fields: []
    property string submitText: "Sign in"
    property string busy: ""         // sent, and being checked: its button says this
    property bool requireAll: true   // false: any one field is enough
    property string message: ""
    property bool error: false
    property var values: ({})
    property int editing: -1
    signal submitted(var values)

    onFieldsChanged: {
        const v = {}
        for (const f of fields) v[f.id] = f.value || ""
        values = v
    }

    function setValue(id, text) {
        const v = Object.assign({}, values)
        v[id] = text
        values = v
    }
    function edit(index) {
        editing = index
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    function stopEditing() {
        keyboard.visible = false
        editing = -1
        list.forceActiveFocus()
    }
    function toggleKeyboard() {
        if (keyboard.visible) stopEditing()
        else if (fields && fields.length) edit(0)
    }
    function filled(f) { return (values[f.id] || "").trim() !== "" && values[f.id] !== "https://" }
    // A field marked optional never holds the form back.
    readonly property bool complete: requireAll ? fields.every(f => f.optional || filled(f)) : fields.some(f => filled(f))

    Backing { target: column; padding: 28 }
    Column {
        id: column
        anchors { top: parent.top; topMargin: 40; horizontalCenter: parent.horizontalCenter }
        width: Math.min(1100, parent.width)
        spacing: 32
        Text {
            width: parent.width
            text: root.message
            color: root.error ? Theme.bad : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: 1.2
        }
        MenuList {
            id: list
            width: parent.width
            focus: true
            items: root.fields.map((f, i) => ({
                text: f.label,
                detail: !root.values[f.id] ? (f.saved ? "••••••••  " + (f.savedText || "Saved") : "Not set")
                        : f.kind === "secret" ? "•".repeat(Math.min(16, Math.max(4, root.values[f.id].length))) : root.values[f.id],
                action: () => root.edit(i)
            })).concat([{
                text: root.submitText, busy: root.busy,
                enabled: root.complete,
                action: () => root.submitted(root.values)
            }])
        }
    }

    // What is being typed, above the keyboard.
    Rectangle {
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
        width: keyboard.width
        height: 96
        radius: Theme.pill(height)
        color: Theme.glass
        border.color: Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 32; rightMargin: 32 }
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideLeft
            text: {
                if (root.editing < 0 || !root.fields[root.editing]) return ""
                const f = root.fields[root.editing]
                const val = root.values[f.id] || ""
                return (f.kind === "secret" ? "•".repeat(val.length) : val) + "▏"
            }
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
        }
    }

    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
        onTyped: (text) => {
            const id = root.fields[root.editing].id
            root.setValue(id, (root.values[id] || "") + text)
        }
        onBackspace: {
            const id = root.fields[root.editing].id
            root.setValue(id, (root.values[id] || "").slice(0, -1))
        }
        onEnter: root.stopEditing()
        onClosed: root.stopEditing()
    }
}
