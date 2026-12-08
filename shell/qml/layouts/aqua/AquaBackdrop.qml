import QtQuick
import Mudos

// The desktop: deep blue rising to the flavour, ribbons of light across it.
ShaderEffect {
    property color tint: Qt.lighter(Theme.accent, 1.05)
    fragmentShader: "qrc:/shaders/aquadesk.frag.qsb"
}
