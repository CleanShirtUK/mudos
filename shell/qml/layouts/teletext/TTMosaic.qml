import QtQuick
import Mudos

// Block graphics: a picture given as rows of characters ("#" lit, anything
// else dark), each lit dot a block of half a cell wide and a third of a cell
// tall, as teletext mosaics are. Separated: a dark line round each block.
Item {
    id: mosaic
    property int col: 0
    property int row: 0
    property var picture: []
    property color fg: "white"
    property bool separated: false
    x: col * 10
    y: row * 20
    width: (picture.length ? picture[0].length : 0) * 5
    height: picture.length * 20 / 3
    Repeater {
        model: {
            const dots = []
            mosaic.picture.forEach((line, r) => {
                for (let c = 0; c < line.length; c++) if (line[c] === "#") dots.push({ c: c, r: r })
            })
            return dots
        }
        Rectangle {
            required property var modelData
            x: modelData.c * 5
            y: Math.round(modelData.r * 20 / 3)
            width: mosaic.separated ? 4 : 5
            height: Math.round((modelData.r + 1) * 20 / 3) - Math.round(modelData.r * 20 / 3) - (mosaic.separated ? 1 : 0)
            color: mosaic.fg
        }
    }
}
