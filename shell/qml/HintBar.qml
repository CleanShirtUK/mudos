import QtQuick
import Mudos

// Bottom-right row of what each button does on the current screen.
// hints: [{button: "a", text: "Play"}, ...]
Row {
    property var hints: []
    spacing: 40
    Repeater {
        model: parent.hints
        ButtonHint {
            required property var modelData
            button: modelData.button
            text: modelData.text
        }
    }
}
