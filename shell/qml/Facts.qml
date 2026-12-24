import QtQuick
import Mudos

// A few short facts on a line ("2019   Action, Adventure   Night Kiln Studio"),
// told apart by space alone, never a symbol. Three at most: with more, no eye
// can tell where one ends. A fact that does not fit goes to the next line whole.
Flow {
    id: facts
    property var items: []               // strings; empty ones are left out
    property color ink: Theme.text       // the first fact
    property color rest: ink             // the others (dimmer, on a caption)
    property int size: Theme.textBody
    readonly property var shown: (items || []).filter(x => !!x)
    readonly property int gap: Math.round(size * 1.1)
    visible: shown.length > 0
    Repeater {
        model: facts.shown
        Text {
            required property var modelData
            required property int index
            text: modelData
            // The gap is the fact's own, so wrapped lines sit as close as a paragraph's.
            rightPadding: index < facts.shown.length - 1 ? facts.gap : 0
            width: Math.min(implicitWidth, facts.width)
            wrapMode: Text.WordWrap
            color: index ? facts.rest : facts.ink
            font.family: Theme.font
            font.pixelSize: facts.size
        }
    }
}
