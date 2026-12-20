import QtQuick
import Mudos
import "layouts/blades" as Blades

// Take the guide's metal sheet and shade it like its title band so white
// panel text stays legible. Liquid uses the same refraction as Glass.
Item {
    id: panel
    property real radius: Theme.radiusLarge
    property bool solid: true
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

    Glass {
        anchors.fill: parent
        visible: !panel.blade
        radius: panel.radius
        solid: panel.solid
    }
    Loader {
        anchors.fill: parent
        active: panel.blade
        sourceComponent: Component {
            Item {
                Blades.BladeMetal {
                    width: parent.width - (panel.guideBlade ? 40 : 0)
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
                    width: parent.width - 40
                    height: panel.bladeHeader
                    bulge: panel.curveBulge
                    bladeHeight: parent.height
                }
                Blades.BladeBand {
                    visible: panel.guideBlade
                    anchors.bottom: parent.bottom
                    width: parent.width - 40
                    height: panel.bladeFooter
                    footer: true
                    bulge: panel.curveBulge
                    bladeHeight: parent.height
                    bladeY: parent.height - height
                }
                Blades.BladeEdge {
                    visible: panel.guideBlade
                    inner: parent.width - 8
                    reach: 124
                    strip: 64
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
