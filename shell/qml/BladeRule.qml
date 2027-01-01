import QtQuick

// Blades: the line between two rows, cut into the page: dark, with light
// caught under it. Every one is the same number of screen pixels thick.
Item {
    id: rule
    property real strength: 1
    height: 3
    ShaderEffect {   // with room round it, for the line to settle on whole pixels
        y: -3; width: parent.width; height: 9
        readonly property real h: 9
        readonly property real at: 3
        readonly property real strength: rule.strength
        fragmentShader: "qrc:/shaders/bladerule.frag.qsb"
    }
}
