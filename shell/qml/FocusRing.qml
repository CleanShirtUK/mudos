import QtQuick
import QtQuick.Shapes
import Mudos

// The focus: a ring in the accent with a glow that gently breathes, so the
// selected thing is findable from across the room. anchors.fill the item; it
// draws just outside. Width, glow and pulse come from the theme (Theme.focus).
// With focus.offset, the thing also casts a solid shadow that far right and
// down, with no blur: focus.offsetColor (the accent darkened by
// focus.offsetShade when empty), a dark line (focus.offsetLine) before it.
Item {
    id: ring
    property real radius: Theme.radius
    property color tint: Theme.accent
    readonly property var style: Theme.focus
    readonly property color edge: style.color === "accent" ? tint : Theme.named(style.color)
    anchors.margins: -style.gap
    // Square corners stay square, however far out the ring sits.
    readonly property real corner: radius > 0 ? radius + style.gap : 0
    readonly property color cast: style.offsetColor || Qt.darker(tint, style.offsetShade)

    ShaderEffect {   // glow: fading smoothly out from the ring, no edge of its own
        id: glow
        visible: ring.style.glowWidth > 0
        anchors.fill: parent
        anchors.margins: -spread
        readonly property real spread: ring.style.glowWidth * 1.8
        property size size: Qt.size(width, height)
        property real radius: ring.corner
        property real inset: spread
        property color color: Theme.fade(ring.tint, Math.min(1, ring.style.glowAlpha * 1.3))
        fragmentShader: "qrc:/shaders/ringglow.frag.qsb"
        SequentialAnimation on opacity {
            running: ring.visible && ring.style.pulse > 0
            paused: running && !Ui.ambient
            loops: Animation.Infinite
            NumberAnimation { from: ring.style.pulseLow; to: 1; duration: ring.style.pulse / 2; easing.type: Easing.InOutSine }
            NumberAnimation { from: 1; to: ring.style.pulseLow; duration: ring.style.pulse / 2; easing.type: Easing.InOutSine }
        }
    }
    Loader {   // the hard shadow: only the part that shows past the ring
        active: ring.style.offset > 0 && ring.corner > 0
        anchors.fill: parent
        sourceComponent: Shape {
            id: cast
            preferredRendererType: Shape.CurveRenderer
            readonly property real o: ring.style.offset
            readonly property real r: Math.max(0.01, ring.corner)
            readonly property real w: width - 1     // tucked a pixel under the ring
            readonly property real h: height - 1
            ShapePath {
                strokeWidth: -1
                fillColor: ring.cast
                startX: cast.w - cast.r / 2; startY: cast.o
                PathLine { x: cast.width + cast.o - cast.r; y: cast.o }
                PathArc { x: cast.width + cast.o; y: cast.o + cast.r; radiusX: cast.r; radiusY: cast.r }
                PathLine { x: cast.width + cast.o; y: cast.height + cast.o - cast.r }
                PathArc { x: cast.width + cast.o - cast.r; y: cast.height + cast.o; radiusX: cast.r; radiusY: cast.r }
                PathLine { x: cast.o + cast.r; y: cast.height + cast.o }
                PathArc { x: cast.o; y: cast.height + cast.o - cast.r; radiusX: cast.r; radiusY: cast.r }
                PathLine { x: cast.o; y: cast.h - cast.r / 2 }
                PathLine { x: cast.r; y: cast.h }
                PathLine { x: cast.w - cast.r; y: cast.h }
                PathArc { x: cast.w; y: cast.h - cast.r; radiusX: cast.r; radiusY: cast.r; direction: PathArc.Counterclockwise }
                PathLine { x: cast.w; y: cast.r }
            }
        }
    }
    Item {   // the same, square: a dark line along the ring, then the block
        visible: ring.style.offset > 0 && ring.corner === 0
        anchors.fill: parent
        readonly property real o: ring.style.offset
        readonly property real ink: ring.style.offsetLine
        Rectangle { x: parent.width; y: 0; width: parent.ink; height: parent.height + parent.ink; color: Theme.background }
        Rectangle { x: 0; y: parent.height; width: parent.width + parent.ink; height: parent.ink; color: Theme.background }
        Rectangle { x: parent.width + parent.ink; y: parent.o; width: parent.o - parent.ink; height: parent.height; color: ring.cast }
        Rectangle { x: parent.o; y: parent.height + parent.ink; width: parent.width; height: parent.o - parent.ink; color: ring.cast }
    }
    Brackets {
        visible: ring.style.shape === "brackets"
        anchors.fill: parent
        size: Math.min(36, Math.min(ring.width, ring.height) / 4)
        thickness: ring.style.width
        color: ring.edge
    }
    Rectangle {   // ring
        visible: ring.style.shape !== "brackets"
        anchors.fill: parent
        radius: ring.corner
        color: "transparent"
        border.width: ring.style.width
        border.color: ring.edge
    }
    Rectangle {   // shine along the top of the ring
        visible: ring.style.shine > 0 && ring.style.shape !== "brackets"
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: ring.radius; rightMargin: ring.radius }
        height: 2
        color: Qt.rgba(1, 1, 1, ring.style.shine)
    }
}
