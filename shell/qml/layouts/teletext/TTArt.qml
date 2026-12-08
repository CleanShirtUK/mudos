import QtQuick
import Mudos

// A game's picture as teletext could show it: in blocks, in eight colours.
Item {
    id: art
    property int col: 0
    property int row: 0
    property int cols: 16
    property int rows: 16
    property var game: null
    property string kind: "cover"
    x: col * 10
    y: row * 20
    width: cols * 10
    height: rows * 20
    GameArt {
        id: picture
        anchors.fill: parent
        kind: art.kind
        art: art.game ? art.game.art : ({})
        title: ""
        provider: art.game ? art.game.provider : ""
        visible: false
    }
    ShaderEffect {
        anchors.fill: parent
        visible: !!art.game
        property real cols: art.cols * 2      // dots: a block is half a cell by a third
        property real rows: art.rows * 3
        property variant source: ShaderEffectSource { sourceItem: picture; hideSource: true; smooth: true }
        fragmentShader: "qrc:/shaders/teletextart.frag.qsb"
    }
}
