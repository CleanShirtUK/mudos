pragma Singleton
import QtQuick
import Mudos

// One sweep for every placeholder's shimmer, so they read as one light
// crossing the screen. Runs only while a placeholder is shown (count).
QtObject {
    id: root
    property int count: 0
    property real sweep: 0
    property NumberAnimation run: NumberAnimation {
        target: root; property: "sweep"; from: 0; to: 1
        duration: Motion.ms(1800); loops: Animation.Infinite
        running: root.count > 0 && Motion.full
    }
}
