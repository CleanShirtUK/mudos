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
    // (lean is not used: the band keeps one angle, cardsheen.frag.)
    fragmentShader: "qrc:/shaders/cardsheen.frag.qsb"
    // The sweep starts once the lens has landed on the card (Motion.lensMoving),
    // whichever way it came: started at once, it ran under the moving lens on
    // a sideways move and was only seen on vertical ones.
    property bool lensed: false
    property bool waiting: false
    function sweepNow() { waiting = false; landed.stop(); sweeping.restart(); idling.restart() }
    function chosen() {
        if (selected && wanted) { if (lensed) { waiting = true; landed.restart() } else sweepNow() }
        else { waiting = false; landed.stop(); idling.stop() }
    }
    onSelectedChanged: chosen()
    // Made already chosen (GameCard makes it only then).
    Component.onCompleted: if (selected) chosen()
    Connections {
        target: Motion
        enabled: sheen.waiting
        function onLensMovingChanged() { if (!Motion.lensMoving) sheen.sweepNow() }
    }
    Timer { id: landed; interval: 700; onTriggered: sheen.sweepNow() }   // a lens that never moved
    NumberAnimation on sweep { id: sweeping; running: false; from: 0; to: 1.001; duration: Motion.ms(620); easing.type: Easing.OutCubic }
    // The slow glint pauses with the rest of the ambient motion (Ui.ambient):
    // left running it kept the whole screen redrawing on an idle console.
    NumberAnimation on idle { id: idling; running: false; paused: running && (!Ui.ambient || Gamescope.gameInFront)
                              from: 0; to: 1; duration: Motion.ms(5200); loops: Animation.Infinite }
}
