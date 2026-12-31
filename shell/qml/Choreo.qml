import QtQuick
import Mudos

// An entrance (Motion.cue): the thing fades in and settles a few pixels into
// place, everything at once. Nothing flies in, grows, or waits its turn.
// Nothing happens unless the theme's choreography is "full". Give it the item
// and use its parts:
//   Choreo { id: enter; target: card }
//   card.transform: [enter.shift];  card.opacity: enter.fade
// It also plays when the item is made during a beat (a shelf rebuilt by a
// regroup), so cards that arrive with new data come in the same way.
Item {
    id: choreo
    property Item target: parent
    property var kinds: ["boot", "enter"]
    readonly property real distance: 12     // how far it settles, px
    width: 0; height: 0
    visible: false

    property real dy: 0
    property real fade: 1
    readonly property Translate shift: Translate { y: choreo.dy }

    function play(elapsed) {
        const t = target
        if (!Motion.full || !t || !t.visible || !t.Window.window || !kinds.includes(Motion.beat)) return
        run.stop()
        dy = distance; fade = 0
        // The boot screen is still clearing: come in as it goes.
        pause.duration = Motion.beat === "boot" ? Math.max(0, Motion.settleTime - (elapsed || 0)) : 0
        run.start()
    }
    // Where it ends, at once (a button during the boot, Reduced motion).
    // (complete() leaves an animation that has not started where it was.)
    function rest() { run.stop(); dy = 0; fade = 1 }
    SequentialAnimation {
        id: run
        PauseAnimation { id: pause }
        ParallelAnimation {
            NumberAnimation { target: choreo; property: "dy"; to: 0; duration: Motion.settleTime; easing.type: Motion.curve }
            NumberAnimation { target: choreo; property: "fade"; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
        }
    }
    // Stops where it is when the theme stops choreographing (Reduced motion).
    Connections {
        target: Motion
        // A page opening: only what is made with it moves (below), not the
        // page being left.
        function onCued(kind) { if (kind !== "enter") choreo.play(0) }
        function onSettled() { choreo.rest() }
        function onFullChanged() { if (!Motion.full) choreo.rest() }
    }
    // Made on the beat: hidden at once and started a moment later (once it
    // is placed). Made asynchronously (a Loader, a view's incubated cards), it
    // can be drawn in between: it must not show at rest, then vanish to enter.
    Component.onCompleted: {
        if (!Motion.inBeat() || !kinds.includes(Motion.beat)) return
        fade = 0
        Qt.callLater(() => { if (!choreo || !choreo.play) return; choreo.play(Motion.sinceBeat()); if (!run.running) choreo.rest() })
    }
}
