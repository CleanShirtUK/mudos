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
    // Print dots over the whole of it (backdrop.dots: alpha 0 = none; size and
    // step in pixels), drawn once.
    Canvas {
        id: dots
        readonly property var dot: root.style.dots
        anchors.fill: parent
        visible: dot.alpha > 0
        readonly property var key: [dot, Theme.accent, width, height]
        onKeyChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            if (dot.alpha <= 0) return
            ctx.fillStyle = Theme.fade(Qt.color(Theme.named(dot.color)), dot.alpha)
            for (let y = dot.step / 2; y < height; y += dot.step)
                for (let x = dot.step / 2; x < width; x += dot.step)
                    ctx.fillRect(x - dot.size / 2, y - dot.size / 2, dot.size, dot.size)
        }
    }
    // A perspective grid running to the horizon (backdrop.grid, alpha 0 = none)
    // and thin streaks of light (backdrop.streaks: {x, y, length, angle, color,
    // alpha}, in fractions of the screen and degrees).
    Canvas {
        id: lines
        anchors.fill: parent
        visible: root.style.grid.alpha > 0 || root.style.streaks.length > 0
        readonly property var key: [root.style, Theme.accent, Theme.accent2, width, height]
        onKeyChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d"), w = width, h = height, g = root.style.grid
            ctx.reset()
            if (g.alpha > 0) {
                const col = Theme.named(g.color), y0 = h * g.horizon, n = g.lines
                ctx.lineWidth = 1
                for (let i = -n; i <= n; i++) {          // rays from the vanishing point
                    const grad = ctx.createLinearGradient(0, y0, 0, h)
                    grad.addColorStop(0, Theme.fade(col, 0))
                    grad.addColorStop(1, Theme.fade(col, g.alpha))
                    ctx.strokeStyle = grad
                    ctx.beginPath(); ctx.moveTo(w / 2, y0); ctx.lineTo(w / 2 + i * w / n * 1.6, h); ctx.stroke()
                }
                for (let j = 1; j <= n; j++) {           // rungs, closer together towards the horizon
                    const f = Math.pow(j / n, 2.2), y = y0 + (h - y0) * f
                    ctx.strokeStyle = Theme.fade(col, g.alpha * f)
                    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke()
                }
            }
            for (const st of root.style.streaks) {
                const col = Theme.named(st.color), len = st.length * w
                ctx.save()
                ctx.translate(st.x * w, st.y * h)
                ctx.rotate(st.angle * Math.PI / 180)
                const grad = ctx.createLinearGradient(-len / 2, 0, len / 2, 0)
                grad.addColorStop(0, Theme.fade(col, 0))
                grad.addColorStop(0.5, Theme.fade(col, st.alpha))
                grad.addColorStop(1, Theme.fade(col, 0))
                ctx.fillStyle = grad
                ctx.fillRect(-len / 2, -1, len, 2)
                ctx.restore()
            }
        }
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
