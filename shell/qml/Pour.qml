import QtQuick
import Mudos

// A dialog's card pouring out of a drop when it is shown (Liquid): it swells
// from a small bead, wide before tall, like liquid finding its shape; the
// scrim behind it darkens with it. Otherwise (Reduced motion, other themes)
// it is simply there.
//   Pour { id: pour; shown: dialog.visible; card: box }
//   box: transform: pour.scale; opacity: pour.fade
//   scrim: opacity: pour.dim
Item {
    id: pour
    property bool shown: false
    // Its sounds: dialog (dialog-open, dialog-close) or sheet (sheet-…).
    property string sound: "dialog"
    property Item card: null
    // Where it pours from, in the card: its centre, or (sheets) its side.
    property real originX: card ? card.width / 2 : 0
    property real originY: card ? card.height / 2 : 0
    property real sx: 1
    property real sy: 1
    property real fade: 1
    property real dim: 1
    readonly property Scale scale: Scale { origin.x: pour.originX; origin.y: pour.originY; xScale: pour.sx; yScale: pour.sy }

    onShownChanged: {
        Sounds.play(sound + (shown ? "-open" : "-close"))
        if (!shown) { pouring.stop(); Motion.pouring = false; sx = 1; sy = 1; fade = 1; dim = 1; return }
        // A lens inside starts with the card, not handed over from behind it.
        Motion.lensAt = 0
        if (!Motion.full) return
        Motion.pouring = true
        sx = 0.3; sy = 0.12; fade = 0; dim = 0
        pouring.restart()
        Motion.cue("dialog", { sound: false })
    }
    ParallelAnimation {
        id: pouring
        onStopped: Motion.pouring = false
        SpringAnimation { target: pour; property: "sx"; to: 1; spring: Motion.spring(4.2); damping: Motion.damping(0.32); epsilon: 0.002 }
        SequentialAnimation {
            PauseAnimation { duration: Motion.ms(40) }
            SpringAnimation { target: pour; property: "sy"; to: 1; spring: Motion.spring(3.4); damping: Motion.damping(0.36); epsilon: 0.002 }
        }
        NumberAnimation { target: pour; property: "fade"; to: 1; duration: Motion.ms(160); easing.type: Easing.OutQuad }
        NumberAnimation { target: pour; property: "dim"; to: 1; duration: Motion.ms(260); easing.type: Easing.OutQuad }
    }
}
