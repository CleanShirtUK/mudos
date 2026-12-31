import QtQuick
import Mudos

// A card's glass bezel (Liquid): thin while it waits, thicker and tinted
// when chosen, the change eased so the glass thickens rather than jumps.
LiquidGlass {
    id: bezel
    property bool selected: false
    // The view draws the selection as a lens (CardLens): the chosen card's
    // own bezel gives way to it, quickly, and comes back slowly once the lens
    // has left, so the two never sit on each other.
    property bool lensed: false
    // Gone before the lens reaches it (at once, as it is chosen), and on the
    // card the lens leaves, kept gone until the lens has arrived (Motion.lensMoving):
    // the two are never drawn over each other.
    property bool held: false
    onSelectedChanged: { held = !selected && lensed; if (held) release.restart() }
    Connections {
        target: Motion
        enabled: bezel.held
        function onLensMovingChanged() { if (!Motion.lensMoving) bezel.held = false }
    }
    Timer { id: release; interval: 400; onTriggered: bezel.held = false }   // in case the lens never moved
    readonly property bool givenWay: lensed && (selected || held)
    // Driven here, not by a Behavior switched by the same flag (which of the
    // two updated first decided whether it faded or popped back).
    opacity: 1
    onGivenWayChanged: {
        if (givenWay) { comeBack.stop(); opacity = 0 }
        else if (Motion.full) comeBack.restart()
        else opacity = 1
    }
    Component.onCompleted: if (givenWay) opacity = 0
    NumberAnimation { id: comeBack; target: bezel; property: "opacity"; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
    visible: Theme.surfaceStyle.material === "liquid" && opacity > 0.01
    radius: Theme.radius + 8
    bevel: 10
    refraction: selected ? 28 : 18
    aberration: selected ? 0.3 : 0.15
    frost: 2
    shine: selected ? 1.1 : 0.7
    tint: selected ? Theme.fade(Theme.accent, 0.16) : Qt.rgba(1, 1, 1, 0.05)
    Behavior on refraction { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
    Behavior on aberration { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
    Behavior on shine { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
    Behavior on tint { ColorAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
}
