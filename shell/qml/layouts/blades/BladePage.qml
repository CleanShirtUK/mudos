import QtQuick
import Mudos

// The face of a blade, drawn once for whatever is laid on it: the open page
// (BladesBackdrop, BladeStack), the one turning over it, and the in-game
// menu's sheet. See bladepage.frag.
ShaderEffect {
    property color tint: Theme.blade
    property real sideL: -40
    property real sideR: width + 40
    property real leftBow: 0
    property real rightBow: 0
    property real headY: Theme.barHeight
    property real footY: height - Theme.footHeight
    property real bands: 1
    property real swirl: 1
    property real pale: 0
    property real lip: 0
    property real centre: width / 2
    readonly property real w: width
    readonly property real h: height
    fragmentShader: "qrc:/shaders/bladepage.frag.qsb"
}
