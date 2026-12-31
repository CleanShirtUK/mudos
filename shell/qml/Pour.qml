import QtQuick
import Mudos

// A dialog or sheet coming up: its card and the scrim behind it fade in
// together, quickly and in place. Never scaled or moved: its glass (Liquid)
// bends exactly what is behind it from the first frame. With Reduced motion,
// and in themes without choreography, it is simply there.
//   Pour { id: pour; shown: dialog.visible }
//   box: opacity: pour.fade;  scrim: opacity: pour.fade
Item {
    id: pour
    property bool shown: false
    // Its sounds: dialog (dialog-open, dialog-close) or sheet (sheet-…).
    property string sound: "dialog"
    property real fade: 1

    onShownChanged: {
        Sounds.play(sound + (shown ? "-open" : "-close"))
        if (!shown || !Motion.full) { fading.stop(); fade = 1; return }
        fade = 0
        fading.restart()
        Motion.cue("dialog", { sound: false })
    }
    NumberAnimation { id: fading; target: pour; property: "fade"; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
}
