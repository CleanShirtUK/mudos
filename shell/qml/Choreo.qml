import QtQuick
import Mudos

// An entrance on the beat (Motion.cue): the thing slides in from the side the
// front comes from, scales up and fades in, after a delay that depends on
// where it is on screen, so a screenful of cards arrives in order and lands
// as the backdrop's crest passes under it. Nothing happens unless the theme's
// choreography is "full". Give it the item and use its parts:
//   Choreo { id: enter; target: card }
//   card.transform: [enter.shift, enter.grow];  card.opacity: enter.fade
// It also plays when the item is made during a beat (a shelf rebuilt by a
// regroup), so cards that arrive with new data join the same front.
Item {
    id: choreo
    property Item target: parent
    property var kinds: ["boot", "space", "regroup", "enter"]
    property real distance: 110     // how far it travels in, px
    property real lift: 0.94        // the scale it grows from
    property real extraDelay: 0     // after its place on the front (a header before its cards)
    property real bootDelay: 900    // at boot, after the bar and the title (Motion.cue("boot"))
    width: 0; height: 0
    visible: false

    property real dx: 0
    property real dy: 0
    property real sc: 1
    property real fade: 1
    readonly property Translate shift: Translate { x: choreo.dx; y: choreo.dy }
    readonly property Scale grow: Scale {
        origin.x: choreo.target ? choreo.target.width / 2 : 0
        origin.y: choreo.target ? choreo.target.height / 2 : 0
        xScale: choreo.sc; yScale: choreo.sc
    }

    readonly property var sp: Motion.springs.card
    function play(elapsed) {
        const t = target
        if (!Motion.full || !t || !t.visible || !t.Window.window) return
        const info = Motion.beatInfo, dir = info.direction || "right", kind = Motion.beat
        if (!kinds.includes(kind)) return
        let fx = 0, fy = 0
        if (kind === "regroup" || dir === "diagonal") fy = -0.45
        else if (kind === "enter") fy = 0.3
        else if (dir === "left") fx = -1
        else if (dir === "up") fy = -1
        else if (dir === "down") fy = 1
        else fx = 1
        const far = kind === "boot" ? distance * 1.6 : distance
        const wait = Math.max(0, Motion.delayFor(t) + Motion.ms(extraDelay + (kind === "boot" ? bootDelay : 0)) - (elapsed || 0))
        run.stop()
        dx = fx * far; dy = fy * far; sc = lift; fade = 0
        pause.duration = wait
        run.start()
    }
    // Where it ends, at once (a button during the boot, Reduced motion).
    // (complete() leaves an animation that has not started where it was.)
    function rest() { run.stop(); dx = 0; dy = 0; sc = 1; fade = 1 }
    SequentialAnimation {
        id: run
        PauseAnimation { id: pause }
        ParallelAnimation {
            SpringAnimation { target: choreo; property: "dx"; to: 0; spring: Motion.spring(choreo.sp.spring); damping: Motion.damping(choreo.sp.damping); epsilon: 0.25 }
            SpringAnimation { target: choreo; property: "dy"; to: 0; spring: Motion.spring(choreo.sp.spring); damping: Motion.damping(choreo.sp.damping); epsilon: 0.25 }
            SpringAnimation { target: choreo; property: "sc"; to: 1; spring: Motion.spring(choreo.sp.spring); damping: Motion.damping(choreo.sp.damping); epsilon: 0.002 }
            NumberAnimation { target: choreo; property: "fade"; to: 1; duration: Motion.ms(240); easing.type: Easing.OutCubic }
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
