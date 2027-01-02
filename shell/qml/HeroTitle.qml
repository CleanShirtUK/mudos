import QtQuick
import Mudos

// The one big name on a screen, over its art: one line, ending in "…", or as
// many as `lines`, set smaller where they are still not enough. Where the
// theme is hard-edged, on a solid black shadow.
Item {
    id: hero
    property string text: ""
    property int lines: Theme.panes ? 1 : 2
    property color ink: Theme.text
    property int size: Theme.titleSize(text, width)
    property real less: 1
    onTextChanged: less = 1
    readonly property alias lineCount: words.lineCount
    implicitHeight: words.implicitHeight
    height: implicitHeight
    component Words: Text {
        width: hero.width
        text: hero.text
        textFormat: Text.PlainText
        font.family: Theme.heroFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Math.round(hero.size * hero.less)
        font.weight: Theme.panes ? Theme.heroWeight : Font.Bold
        wrapMode: hero.lines > 1 ? Text.WordWrap : Text.NoWrap
        maximumLineCount: hero.lines
        elide: Text.ElideRight
    }
    Words { visible: Theme.hard; x: 8; y: 8; color: "black" }
    Words { id: words; color: hero.ink; onTruncatedChanged: Qt.callLater(hero.fit) }
    onLessChanged: Qt.callLater(fit)
    onWidthChanged: less = 1
    function fit() { if (words.truncated && lines > 1 && less > 0.6) less -= 0.1 }
}
