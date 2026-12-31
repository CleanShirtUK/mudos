import QtQuick
import Mudos

// A soft dark glow around a label's letters, with no edge of its own: it
// keeps a title, a shelf's name or the clock readable over bright lines or
// art, where the layout leaves labels on the wallpaper (Theme.bareWallpaper;
// docs/themes/README.md). Labels are not content, so they get this, not a
// panel (Backing). Put it before the target, in the same parent:
//   Halo { target: title }
Item {
    id: halo
    property Item target: null
    property real radius: 16
    property color color: Qt.rgba(0, 0, 0, 0.5)   // softer: enough to lift text off bright lines, not a dark smudge
    property bool wanted: true
    // Where the target's parent sits in this one's, when they differ.
    property point offset: Qt.point(0, 0)
    readonly property real pad: Math.ceil(radius)
    visible: wanted && Theme.surfaceStyle.halo && Theme.bareWallpaper && !!target && target.visible && target.width > 0 && target.height > 0
    x: target ? target.x + offset.x - pad : 0
    y: target ? target.y + offset.y - pad : 0
    width: target ? target.width + 2 * pad : 0
    height: target ? target.height + 2 * pad : 0
    z: target ? target.z - 0.01 : 0
    opacity: target ? target.opacity : 0

    ShaderEffectSource {
        id: letters
        sourceItem: halo.visible ? halo.target : null
        sourceRect: Qt.rect(-halo.pad, -halo.pad, halo.width, halo.height)
        hideSource: false
        visible: false
        smooth: true
    }
    ShaderEffect {
        anchors.fill: parent
        visible: halo.visible
        readonly property var source: letters
        readonly property size size: Qt.size(halo.width, halo.height)
        readonly property real radius: halo.radius
        readonly property color color: halo.color
        fragmentShader: "qrc:/shaders/halo.frag.qsb"
    }
}
