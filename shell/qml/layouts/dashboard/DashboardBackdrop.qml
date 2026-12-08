import QtQuick
import Mudos

// Deep blue-black with a cold light behind the core and silver conduits
// sweeping out of it across the screen. Drawn once.
Rectangle {
    id: root
    color: "#03060b"
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Theme.fade(Theme.accent, 0.20) }
            GradientStop { position: 0.45; color: Theme.fade(Theme.accent, 0.05) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    Canvas {
        anchors.fill: parent
        readonly property var key: [Theme.accent, width, height]
        onKeyChanged: requestPaint()
        layer.enabled: true
        onPaint: {
            const ctx = getContext("2d"), w = width, h = height
            ctx.reset()
            const cx = w * 0.24, cy = h * 0.52
            // Conduits: [end x, end y, control 1, control 2, width]
            const tubes = [
                [w * 1.05, h * 0.08, [w * 0.4, h * 0.1], [w * 0.7, h * -0.05], 26],
                [w * 1.05, h * 0.95, [w * 0.45, h * 0.95], [w * 0.75, h * 1.05], 30],
                [w * -0.05, h * 0.05, [w * 0.1, h * 0.25], [w * 0.0, h * 0.1], 22],
                [w * -0.05, h * 1.0, [w * 0.12, h * 0.85], [w * 0.0, h * 0.95], 24],
                [w * 1.05, h * 0.55, [w * 0.5, h * 0.7], [w * 0.8, h * 0.4], 16],
                [w * 0.6, h * 1.05, [w * 0.3, h * 0.8], [w * 0.5, h * 0.95], 14],
            ]
            const a = Theme.accent
            for (const t of tubes) {
                const path = () => { ctx.beginPath(); ctx.moveTo(cx, cy); ctx.bezierCurveTo(t[2][0], t[2][1], t[3][0], t[3][1], t[0], t[1]) }
                ctx.lineCap = "round"
                path(); ctx.lineWidth = t[4] + 6; ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.stroke()
                path(); ctx.lineWidth = t[4]; ctx.strokeStyle = "#3b4654"; ctx.stroke()
                path(); ctx.lineWidth = t[4] * 0.6; ctx.strokeStyle = "#6f7c8b"; ctx.stroke()
                path(); ctx.lineWidth = t[4] * 0.25; ctx.strokeStyle = "#c9d2dc"; ctx.stroke()
                path(); ctx.lineWidth = 2; ctx.strokeStyle = Qt.rgba(a.r, a.g, a.b, 0.8); ctx.stroke()
            }
            const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, h * 0.55)
            g.addColorStop(0, Qt.rgba(a.r, a.g, a.b, 0.35)); g.addColorStop(1, "rgba(0,0,0,0)")
            ctx.fillStyle = g; ctx.fillRect(0, 0, w, h)
        }
    }
    Rectangle {   // a fog low down
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: parent.height * 0.4
        gradient: Gradient {
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 1; color: Theme.fade("#9fb4cc", 0.10) }
        }
    }
}
