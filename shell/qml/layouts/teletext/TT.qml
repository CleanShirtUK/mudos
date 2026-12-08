import QtQuick
import Mudos

// Text on the teletext grid: at a column and row, in one of the eight
// colours, on a background that runs `span` cells (to the end of the text if
// 0). `big` is double height: it takes this row and the next.
Item {
    id: tt
    property int col: 0
    property int row: 0
    property string text: ""
    property color fg: "white"
    property color bg: "transparent"
    property int span: 0
    property bool big: false
    property bool flash: false
    x: col * 10
    y: row * 20
    width: (span > 0 ? span : text.length) * 10
    height: big ? 40 : 20
    Rectangle { anchors.fill: parent; color: tt.bg }
    Text {
        id: label
        y: 1
        text: tt.text
        color: tt.fg
        font.family: "DejaVu Sans Mono"
        font.pixelSize: 16
        font.weight: Font.Bold
        font.letterSpacing: 10 - fm.advanceWidth("M")
        transform: Scale { yScale: tt.big ? 2 : 1 }
        opacity: tt.flash && blink.off ? 0 : 1
    }
    FontMetrics { id: fm; font: label.font }
    Timer {
        id: blink
        property bool off: false
        running: tt.flash && tt.visible
        interval: 600; repeat: true
        onTriggered: off = !off
    }
}
