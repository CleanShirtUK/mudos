import QtQuick
import Mudos

// A progress bar: value 0..1, or any negative value for "working, unknown amount".
Item {
    id: strip
    property real value: 0
    property color color: Theme.hard ? Theme.text : Theme.accent
    readonly property bool indeterminate: value < 0
    clip: true

    // Liquid (Full motion): the fill is liquid, with a bright meniscus at
    // its leading edge. While progress is arriving the edge ripples and a
    // current runs through the fill; when it stalls both go still.
    readonly property bool liquid: Theme.surfaceStyle.material === "liquid" && Motion.full
    property real flow: 0          // 1 just after progress, easing to 0 over ~2.5 s
    property real lastValue: 0
    onValueChanged: {
        if (liquid && value > lastValue + 0.0005 && lastValue >= 0) { flowDecay.stop(); flow = 1; flowDecay.restart() }
        lastValue = value
    }
    NumberAnimation on flow { id: flowDecay; running: false; to: 0; duration: 2500; easing.type: Easing.InQuad }
    property real phase: 0
    NumberAnimation on phase {
        running: strip.liquid && strip.flow > 0 && strip.visible
        from: 0; to: 1; duration: 900; loops: Animation.Infinite
    }

    Rectangle {   // the whole way, so what is left shows too
        anchors.fill: parent
        radius: Theme.corner(height / 2)
        color: Theme.fade(Theme.text, 0.2)
    }
    Rectangle {
        id: fill
        visible: !strip.indeterminate
        height: parent.height
        width: parent.width * Math.max(0, Math.min(1, strip.value))
        radius: Theme.corner(height / 2)
        color: strip.color
        Behavior on width { NumberAnimation { duration: 250 } }
        clip: strip.liquid
        // Deeper at the back, lighter towards the edge.
        gradient: strip.liquid ? liquidFill : null
        Gradient {
            id: liquidFill
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.darker(strip.color, 1.25) }
            GradientStop { position: 1; color: Qt.lighter(strip.color, 1.15) }
        }
        // The current: a soft light running towards the edge while it flows.
        Rectangle {
            visible: strip.liquid && strip.flow > 0.02
            width: Math.max(24, strip.height * 8)
            height: parent.height
            x: -width + (parent.width + width) * strip.phase
            opacity: 0.45 * strip.flow
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.7; color: Qt.rgba(1, 1, 1, 0.55) }
                GradientStop { position: 1; color: "transparent" }
            }
        }
    }
    // The meniscus: a bright rounded edge, its bulge rippling while it flows.
    Rectangle {
        visible: strip.liquid && !strip.indeterminate && strip.value > 0 && strip.value < 1
        readonly property real ripple: strip.flow * Math.sin(strip.phase * Math.PI * 4)
        height: parent.height
        width: Math.max(3, strip.height * (0.7 + 0.25 * ripple))
        x: fill.width - width * 0.6
        radius: Theme.corner(width / 2)
        color: Qt.lighter(strip.color, 1.6)
        opacity: 0.55 + 0.45 * strip.flow
    }
    Rectangle {
        id: runner
        visible: strip.indeterminate
        height: parent.height
        width: parent.width * 0.3
        radius: Theme.corner(height / 2)
        color: strip.color
        SequentialAnimation on x {
            running: strip.indeterminate && strip.visible
            loops: Animation.Infinite
            NumberAnimation { from: -runner.width; to: strip.width; duration: 1100; easing.type: Easing.InOutQuad }
        }
    }
}
