import QtQuick
import Mudos

// The time an ambient animation (a backdrop's waves) runs on. It eases to a
// stop when ambient motion pauses (Ui.ambient, a minute without input) or a
// game comes to the front, and speeds up again from standstill when it
// resumes, instead of freezing and jumping back to full speed. Once stopped
// it asks for no more frames, so an idle console still stops redrawing.
//   ShaderEffect { property real t: clock.value; AmbientClock { id: clock; rate: 1; period: 600 } }
Item {
    id: clock
    property real rate: 1        // units per second at full speed
    property real period: 0      // the value wraps back to 0 here (0: never)
    property real pace: 1        // a multiple of the rate (Motion.linePace); 0 holds it still
    property real value: 0
    property int slowDown: 2400  // ms from full speed to standstill
    property int speedUp: 1600   // ms from standstill to full speed
    readonly property bool wanted: Ui.ambient && !Gamescope.gameInFront && clock.visible   // not for a hidden backdrop
    property real speed: wanted ? 1 : 0
    Behavior on speed {
        NumberAnimation {
            duration: clock.wanted ? clock.speedUp : clock.slowDown
            easing.type: Easing.InOutSine
        }
    }
    FrameAnimation {
        running: clock.speed > 0 && clock.pace > 0
        onTriggered: {
            const v = clock.value + Math.min(frameTime, 0.1) * clock.rate * clock.speed * clock.pace
            clock.value = clock.period > 0 ? v % clock.period : v
        }
    }
}
