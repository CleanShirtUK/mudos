import QtQuick
import Mudos

// The chosen picture under a slab of clear glass: its rim bends the picture's
// own edges and catches the light, and its middle is left as it is. Only where
// the theme is glass (Theme.glassy), and made only for the chosen one.
//   CoverGlass { anchors.fill: face; picture: face; shown: card.selected }
Loader {
    id: cover
    property Item picture: null
    property bool shown: false
    property real radius: Theme.radius
    active: shown && Theme.glassy && !!picture
    sourceComponent: Item {
        ShaderEffectSource {
            id: under
            anchors.fill: parent
            sourceItem: cover.picture
            visible: false
        }
        LiquidGlass {
            anchors.fill: parent
            radius: cover.radius
            bevel: 12
            refraction: 8      // no further than the words on it are from its edge
            aberration: 0.1
            frost: 0
            shine: 0.9
            tint: "transparent"
            seesPanel: false
            scene: under
            sceneItem: cover.picture
        }
        FocusRing { anchors.fill: parent; radius: cover.radius }
    }
}
