import QtQuick
import Mudos

// Where in a collection this is: its name, and what is said about it under
// it, a fact a line (how many games, how they are narrowed or sorted).
Column {
    id: heading
    property string title: ""
    property var facts: []
    spacing: 14
    Text {
        width: parent.width
        text: heading.title
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.panes ? Theme.headingFont : Theme.displayFont   // (the display face is too wide for a column)
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.Bold
        wrapMode: Text.WordWrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    Facts {
        width: parent.width
        items: heading.facts
        ink: Theme.textDim
    }
}
