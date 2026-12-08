import QtQuick
import Mudos

// A teletext screen: 48 columns by 25 rows of 10×20 cells, drawn at that
// size and blown up to fill the TV with hard-edged pixels, as a set would.
// Children are placed in cell units with TT, TTMosaic and TTArt.
Item {
    id: screen
    default property alias content: page.data
    readonly property int cols: 48
    readonly property int rows: 25
    anchors.fill: parent
    property bool boxed: false       // only what is drawn shows (over a game)
    Rectangle { anchors.fill: parent; color: "black"; visible: !screen.boxed }
    Item {
        id: page
        width: screen.cols * 10
        height: screen.rows * 20
        layer.enabled: true
        layer.smooth: false
        transform: Scale { xScale: screen.width / page.width; yScale: screen.height / page.height }
    }
}
