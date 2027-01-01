import QtQuick
import Mudos

// One of the cross bar's solid grey glyphs (icons/solid), with a light rim.
// `badge`: a settings' one, a spanner on a disc at its top left.
Item {
    id: glyph
    property string name: ""
    property real tone: 0.6        // how light it is
    property bool badge: false
    property real size: 80
    width: size
    height: size
    component Cut: Item {
        id: cut
        property string file: ""
        property real size: 80
        width: size; height: size
        Image {
            id: picture
            visible: false
            source: cut.file ? "qrc:/qt/qml/Mudos/icons/solid/" + cut.file + ".svg" : ""
            sourceSize: Qt.size(224, 224)
            mipmap: true
        }
        ShaderEffect {
            anchors.fill: parent
            visible: cut.file !== ""
            property var source: picture
            property real tone: glyph.tone
            property vector2d px: Qt.vector2d(1 / Math.max(1, width), 1 / Math.max(1, height))
            fragmentShader: "qrc:/shaders/xmbglyph.frag.qsb"
        }
    }
    Cut {
        file: glyph.name.startsWith("cloud-") ? "cloud" : glyph.name
        size: glyph.badge ? glyph.size * 0.8 : glyph.size
        x: (glyph.width - width) / 2 + (glyph.badge ? glyph.size * 0.12 : 0)
        y: (glyph.height - height) / 2 + (glyph.badge ? glyph.size * 0.07 : 0)
    }
    Cut {
        visible: glyph.badge
        file: glyph.badge ? "badge" : ""
        size: glyph.size * 0.48
        x: glyph.width / 2 - glyph.size * 0.46 - width / 2
        y: glyph.height / 2 - glyph.size * 0.31 - height / 2
    }
}
