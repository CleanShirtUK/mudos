import QtQuick
import Mudos

// Where content will be, before it is there: an empty shape of its final
// size, so nothing moves when the content arrives (docs/themes/README.md,
// "no pop-in"). Liquid: empty glass with a soft light passing through it, in
// step with every other placeholder on screen (Placeholders.sweep). Other
// themes and Reduced motion: the same shape, still.
//   shape: row (a list row), card (a cover or tile), line (a line of text),
//          panel (a side panel or a large block)
Rectangle {
    id: ph
    property string shape: "row"
    readonly property bool liquid: Theme.surfaceStyle.material === "liquid"
    readonly property bool shimmers: liquid && Motion.full && visible && opacity > 0
    radius: shape === "line" ? height / 2 : shape === "panel" ? Theme.radiusLarge : Theme.radius
    border.width: liquid ? 1 : 0
    border.color: Qt.rgba(1, 1, 1, 0.10)

    readonly property color fill: liquid ? Qt.rgba(1, 1, 1, 0.05) : Theme.fade(Theme.text, 0.07)
    readonly property color light: Qt.rgba(1, 1, 1, liquid ? 0.12 : 0.07)
    // Where the light is, across this shape (0..1; outside it, off the shape).
    readonly property real sx: shimmers && Window.window ? mapToItem(null, 0, 0).x : 0
    readonly property real span: Window.window ? Window.width : 1920
    readonly property real at: shimmers ? (Placeholders.sweep * (span + 800) - 400 - sx) / Math.max(1, width) : -10
    readonly property real band: 260 / Math.max(1, width)
    function clamp(v) { return Math.max(0, Math.min(1, v)) }
    color: fill
    gradient: shimmers ? glow : null
    Gradient {
        id: glow
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: ph.fill }
        GradientStop { position: ph.clamp(ph.at - ph.band); color: ph.fill }
        GradientStop { position: ph.clamp(ph.at); color: ph.at >= 0 && ph.at <= 1 ? ph.light : ph.fill }
        GradientStop { position: ph.clamp(ph.at + ph.band); color: ph.fill }
        GradientStop { position: 1; color: ph.fill }
    }
    onShimmersChanged: Placeholders.count += shimmers ? 1 : -1
    Component.onDestruction: if (shimmers) Placeholders.count--
}
