import QtQuick

// A mask that fades a scrolling view out at its bottom edge, so artwork
// passing under the button hints dissolves instead of being covered. Use as
// the maskSource of a MultiEffect on the view:
//   layer.enabled: true
//   layer.effect: MultiEffect { maskEnabled: true; maskSource: fade
//                               maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
//   EdgeFade { id: fade; target: view }
Rectangle {
    property Item target
    property real fadeHeight: 240   // the hint bar and a little above it
    anchors.fill: target
    visible: false
    layer.enabled: true
    gradient: Gradient {
        GradientStop { position: 0.0; color: "white" }
        GradientStop { position: Math.max(0, 1 - fadeHeight / Math.max(1, height)); color: "white" }
        GradientStop { position: 1.0; color: "transparent" }
    }
}
