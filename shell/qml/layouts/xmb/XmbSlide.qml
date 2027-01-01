import QtQuick
import Mudos

// How everything on the cross bar moves: off at once, three quarters of the
// way there in a tenth of a second, and the rest eased in.
NumberAnimation {
    duration: Motion.reduced ? 0 : Motion.ms(480)
    easing.type: Easing.OutExpo
}
