import QtQuick
import Mudos

// Nothing to read sits straight on the wallpaper (docs/themes/README.md): where the
// layout's pages float on it (Theme.bareWallpaper), a panel of the theme's
// glass goes behind `target`, `padding` out from it all round. Put it before
// the target, in the same parent: it follows the target's place, size,
// visibility and opacity. Elsewhere (a layout that backs its pages, or a
// target already on a panel) it draws nothing.
Glass {
    id: backing
    property Item target: null
    property real padding: 20
    // The height to cover, when not the target's (a list shorter than its box).
    property real targetHeight: target ? target.height : 0
    property real targetWidth: target ? target.width : 0
    // Off where something under the target already backs it.
    property bool wanted: true
    // What it backs, while it shows: a list inside needs no panel of its own.
    readonly property Item backs: visible ? target : null
    // Lenses in the target (a selection) bend this panel, not the wallpaper.
    lensOwner: target
    light: true
    radius: Theme.radiusLarge
    covers: null
    // Where the target's parent sits in this one's, when they differ (a list
    // in a Column: the panel goes beside the Column, which would otherwise
    // lay it out as one of its rows).
    property point offset: Qt.point(0, 0)
    x: target ? target.x + offset.x - padding : 0
    y: target ? target.y + offset.y - padding : 0
    width: targetWidth + 2 * padding
    height: targetHeight + 2 * padding
    z: target ? target.z - 0.01 : 0
    opacity: target ? target.opacity : 0
    visible: wanted && Theme.bareWallpaper && !!target && target.visible && targetHeight > 0 && targetWidth > 0
}
