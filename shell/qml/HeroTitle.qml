import QtQuick
import Mudos

// The one big name on a screen, over its art: one line, ending in "…". Where
// the theme is hard-edged, on a solid black shadow.
Item {
    id: hero
    property string text: ""
    property int lines: Theme.panes ? 1 : 2
    property int size: Theme.titleSize(text, width)
    implicitHeight: words.implicitHeight
    height: implicitHeight
    component Words: Text {
        width: hero.width
        text: hero.text
        textFormat: Text.PlainText
        font.family: Theme.heroFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: hero.size
        font.weight: Theme.panes ? Theme.heroWeight : Font.Bold
        wrapMode: hero.lines > 1 ? Text.WordWrap : Text.NoWrap
        maximumLineCount: hero.lines
        elide: Text.ElideRight
    }
    Words { visible: Theme.hard; x: 8; y: 8; color: "black" }
    Words { id: words; color: Theme.text }
}
