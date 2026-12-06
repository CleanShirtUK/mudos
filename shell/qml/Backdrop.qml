import QtQuick
import QtQuick.Shapes
import Mudos

// Behind every screen without game art: the theme's background colour, its
// image if it has one, and its pools of light (Theme.backdrop.glows: position
// and size as fractions of the screen, colour a colour or "accent"/"accent2").
// Static, so it is rendered once and reused.
Rectangle {
    id: root
    readonly property var style: Theme.backdrop
    color: Theme.background
    layer.enabled: true

    Image {
        anchors.fill: parent
        source: Themes.asset(root.style.image)
        visible: source != ""
        opacity: root.style.imageOpacity
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        sourceSize: Qt.size(1920, 1080)
    }
    Repeater {
        model: root.style.glows
        Shape {
            id: shape
            required property var modelData
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillGradient: RadialGradient {
                    centerX: shape.width * shape.modelData.x; centerY: shape.height * shape.modelData.y
                    centerRadius: shape.width * shape.modelData.radius
                    focalX: centerX; focalY: centerY
                    GradientStop { position: 0; color: Theme.fade(Theme.named(shape.modelData.color), shape.modelData.alpha) }
                    GradientStop { position: 1; color: "transparent" }
                }
                PathRectangle { width: shape.width; height: shape.height }
            }
        }
    }
}
