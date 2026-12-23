import QtQuick
import Mudos

// Light on a chosen card (Liquid, Full motion): a sweep as it is chosen,
// then a faint glint drifting over it while it stays chosen.
ShaderEffect {
    id: sheen
    property bool selected: false
    property real lean: 0
    property real radius: Theme.radius
    readonly property bool wanted: Theme.surfaceStyle.material === "liquid" && Motion.full
    visible: wanted && strength > 0.001
    property size size: Qt.size(width, height)
    property real sweep: 2
    property real idle: 0
    property real strength: selected ? 1 : 0
    Behavior on strength { NumberAnimation { duration: Motion.ms(selected ? 90 : Theme.normal) } }
    // One angle whichever way the selection moves: tilted by the lens's
    // sideways speed it swung about from frame to frame (thin bands flying).
    readonly property real leaning: 0
    fragmentShader: "qrc:/shaders/cardsheen.frag.qsb"
    onSelectedChanged: if (selected && wanted) { sweeping.restart(); idling.restart() } else idling.stop()
    NumberAnimation on sweep { id: sweeping; running: false; from: 0; to: 1.001; duration: Motion.ms(620); easing.type: Easing.OutCubic }
    // The slow glint pauses with the rest of the ambient motion (Ui.ambient):
    // left running it kept the whole screen redrawing on an idle console.
    NumberAnimation on idle { id: idling; running: false; paused: running && (!Ui.ambient || Gamescope.gameInFront)
                              from: 0; to: 1; duration: Motion.ms(5200); loops: Animation.Infinite }
}
