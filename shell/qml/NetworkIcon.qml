import QtQuick
import QtQuick.Shapes
import Mudos

// The connection, drawn to match the battery gauge beside it (StatusRow):
// Wi-Fi with its strength, a wired port, connecting, no internet, offline.
// Follows Ui.network (network.changed); takes no room until that is known.
Item {
    id: icon
    property color ink: Theme.text
    property color alert: Theme.warn
    readonly property string link: (Ui.network && Ui.network.state) || "unknown"
    readonly property bool wired: link === "wired" || link === "limited" && Ui.network.kind === "ethernet"
    readonly property bool down: link === "off" || link === "offline"
    readonly property color faint: Theme.fade(ink, 0.3)
    // Arcs lit, the innermost first. Connected is always at least one.
    readonly property int bars: {
        if (link === "connecting") return phase
        if (down) return 0
        const s = (Ui.network && Ui.network.signal) || 0
        return s >= 67 ? 3 : s >= 34 ? 2 : 1
    }
    property int phase: 0
    visible: link !== "unknown"
    readonly property real tall: 30      // drawn on a 30 by 24 grid, this high
    readonly property real pen: 2.5 * 24 / tall      // as thick as the icons' lines
    implicitWidth: (30 + (link === "limited" ? 9 : 0)) * tall / 24
    implicitHeight: tall

    Timer {   // steps, not an animation: three redraws a second at most
        interval: 380
        repeat: true
        running: icon.link === "connecting" && icon.visible && Ui.ambient
        onTriggered: icon.phase = (icon.phase + 1) % 4
    }

    component Arc: ShapePath {
        id: arc
        property int level: 1
        strokeColor: icon.bars >= level ? icon.ink : icon.faint
        strokeWidth: icon.pen
        fillColor: "transparent"
        capStyle: ShapePath.RoundCap
        PathAngleArc { centerX: 15; centerY: 20; radiusX: 1 + 5 * arc.level; radiusY: radiusX; startAngle: 225; sweepAngle: 90 }
    }

    Item {
        width: 30; height: 24
        scale: icon.tall / 24
        transformOrigin: Item.TopLeft
        Shape {   // Wi-Fi: a dot and three arcs, dim where there is no signal
            visible: !icon.wired
            width: 30; height: 24
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "transparent"
                fillColor: icon.down ? icon.faint : icon.ink
                PathAngleArc { centerX: 15; centerY: 20; radiusX: 2.2; radiusY: 2.2; startAngle: 0; sweepAngle: 360 }
            }
            Arc { level: 1 }
            Arc { level: 2 }
            Arc { level: 3 }
            ShapePath {   // struck through: nothing connected
                strokeColor: icon.down ? icon.ink : "transparent"
                strokeWidth: icon.pen
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                startX: 5; startY: 3
                PathLine { x: 25; y: 22 }
            }
        }
        Item {   // wired: a network socket
            visible: icon.wired
            width: 30; height: 24
            Rectangle {
                x: 4; y: 2; width: 22; height: 20; radius: 4
                color: "transparent"
                border.color: icon.ink; border.width: icon.pen
            }
            Repeater {
                model: 3
                Rectangle { required property int index; x: 9 + index * 5; y: 6; width: 2; height: 5; color: icon.ink }
            }
            Rectangle { x: 10; y: 16; width: 10; height: 6; color: icon.ink }
        }
        Item {   // connected, but no internet
            visible: icon.link === "limited"
            x: 32; width: 4; height: 24
            Rectangle { x: 0; y: 4; width: 4; height: 11; radius: 2; color: icon.alert }
            Rectangle { x: 0; y: 18; width: 4; height: 4; radius: 2; color: icon.alert }
        }
    }
}
