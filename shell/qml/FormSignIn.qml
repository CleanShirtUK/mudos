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
    property string submitText: qsTr("Sign in")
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

    // While a field is being typed there is only that field, above the keyboard.
    Backing { quiet: Theme.panes; target: column; padding: column.inset }
    Column {
        id: column
        visible: !keyboard.visible
        readonly property int inset: Theme.boxed ? Theme.inset : 0   // the panel's edge in line with the page's
        y: inset
        x: Theme.panes ? 24 : Math.round((parent.width - width) / 2)   // no box: in line with the title
        width: Math.min(Theme.panes ? 1085 : 1100, parent.width - 2 * inset)
        spacing: 32
        Text {
            width: parent.width
            text: root.message
            color: root.error ? Theme.bad : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: Theme.panes ? 1 : 1.2
        }
        MenuList {
            id: list
            valuesBeside: true
            width: parent.width
            backed: false      // the panel behind the column backs it
            focus: true
            items: root.fields.map((f, i) => ({
                text: f.label,
                detail: !root.values[f.id] ? (f.saved ? "••••••••  " + (f.savedText || qsTr("Saved")) : "")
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
        color: Theme.surface
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 32; rightMargin: 32 }
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideLeft
            textFormat: Text.PlainText
            text: {
                if (root.editing < 0 || !root.fields[root.editing]) return ""
                const f = root.fields[root.editing]
                const val = root.values[f.id] || ""
                // A secret shows its last character, to catch a slip.
                return qsTr("%1: %2").arg(f.label).arg(f.kind === "secret" && val ? "•".repeat(val.length - 1) + val.slice(-1) : val) + "▏"
            }
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.panes ? Theme.textBody : Theme.textLarge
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
