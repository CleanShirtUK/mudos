import QtQuick
import Mudos
import "layouts/blades" as Blades

// Take the guide's metal sheet and shade it like its title band so white
// panel text stays legible. Liquid uses the same refraction as Glass.
Item {
    id: panel
    property real radius: Theme.radiusLarge
    property bool solid: true
    // Off: lays out what is on it but draws no panel (a SideSheet draws it).
    property bool drawn: true
    property string bladeForm: ""
    property string bladeLabel: ""
    property real bladeHeader: 132
    property real bladeFooter: 100
    readonly property bool blade: Theme.layout === "blades"
    readonly property bool guideBlade: blade && bladeForm === "guide"
    readonly property bool bladeNotice: blade && bladeForm === "notice"
    // How far the guide sheet's edge bows: lists on it follow the curve
    // (MenuList.curveRef: this panel).
    readonly property real curveBulge: 22
    // The guide sheet's curved metal edge (OBS-03): `spineGap` in from the
    // right at its middle, `spineStrip` wide, bowing in by curveBulge at the
    // top and foot. The sheet, its bands and the strip all meet along
    // spineX(y), the strip's inner curve.
    readonly property real spineGap: 8
    readonly property real spineStrip: 64
    function spineX(y) {
        if (!guideBlade || height <= 0) return width
        const t = (y - height / 2) / (height / 2)
        return width - spineGap - spineStrip - curveBulge * t * t
    }
    // The right margin that keeps straight-edged content (a header, a grid)
    // clear of the strip at every height: its furthest-in point and a gap.
    readonly property real bladeRightInset: guideBlade ? spineGap + spineStrip + curveBulge + 28 : 0

    // Liquid: the panel as drawn, for a selection on it to bend (LiquidGlass).
    readonly property Item liquidSurface: blade ? null : panelGlass.liquidSurface
    readonly property bool backsContent: true   // lists on it need no backing (Backing.qml)
    Glass {
        id: panelGlass
        anchors.fill: parent
        visible: !panel.blade && panel.drawn
        radius: panel.radius
        solid: panel.solid
        // Kept out of the picture of the screen it takes as it opens (Liquid):
        // a panel filling its parent is that dialog's backing, its text
        // beside it in the parent; otherwise its content is inside it.
        covers: panel.parent && panel.width >= panel.parent.width && panel.height >= panel.parent.height
                ? panel.parent : panel
    }
    Loader {
        anchors.fill: parent
        active: panel.blade
        sourceComponent: Component {
            Item {
                Blades.BladeMetal {   // under the strip, ending well short of its outer edge
                    width: parent.width - (panel.guideBlade ? panel.spineGap + panel.curveBulge + 10 : 0)
                    height: parent.height
                }
                Rectangle {
                    visible: !panel.guideBlade && !panel.bladeNotice
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop { position: 0; color: Theme.fade(Theme.background, 0.64) }
                        GradientStop { position: 1; color: Theme.fade(Theme.background, 0.82) }
                    }
                    border.color: Theme.glassRim
                }
                Blades.BladeBand {   // its end follows the edge's curve (OBS-03)
                    visible: panel.guideBlade
                    width: parent.width - panel.spineGap - panel.curveBulge - 10
                    height: panel.bladeHeader
                    bulge: panel.curveBulge
                    bladeHeight: parent.height
                    lineInset: panel.spineStrip - panel.curveBulge - 10
                }
                Blades.BladeBand {
                    visible: panel.guideBlade
                    anchors.bottom: parent.bottom
                    width: parent.width - panel.spineGap - panel.curveBulge - 10
                    height: panel.bladeFooter
                    footer: true
                    bulge: panel.curveBulge
                    bladeHeight: parent.height
                    bladeY: parent.height - height
                    lineInset: panel.spineStrip - panel.curveBulge - 10
                }
                Blades.BladeEdge {   // only its strip: the sheet shows up to its curve
                    visible: panel.guideBlade
                    clipInner: true
                    inner: parent.width - panel.spineGap
                    reach: panel.spineStrip + panel.curveBulge + 2 * shadowW
                    strip: panel.spineStrip
                    bulge: panel.curveBulge
                    height: parent.height
                    grooveTop: parent.height * 0.25
                    labelSize: 28
                    label: panel.bladeLabel
                }
                Rectangle {
                    visible: !panel.guideBlade
                    anchors.right: parent.right
                    height: parent.height
                    width: panel.bladeNotice ? 10 : 5
                    color: panel.bladeNotice ? "#c6cdd2" : Theme.accent
                }
            }
        }
    }
}
