import QtQuick
import QtQuick.Shapes
import Mudos

// Behind every screen without game art: near-black, lit by two soft pools of
// the console's colours, like light through tinted plastic. Drawn once.
Rectangle {
    color: Theme.background
    layer.enabled: true      // static: render once, reuse
    Shape {
        id: shape
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: shape.width * 0.12; centerY: shape.height * 1.05
                centerRadius: shape.width * 0.62
                focalX: centerX; focalY: centerY
                GradientStop { position: 0; color: Theme.fade(Theme.accent, 0.34) }
                GradientStop { position: 1; color: "transparent" }
            }
            PathRectangle { width: shape.width; height: shape.height }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: shape.width * 0.95; centerY: -shape.height * 0.1
                centerRadius: shape.width * 0.5
                focalX: centerX; focalY: centerY
                GradientStop { position: 0; color: Theme.fade(Theme.accent2, 0.22) }
                GradientStop { position: 1; color: "transparent" }
            }
            PathRectangle { width: shape.width; height: shape.height }
        }
    }
}
