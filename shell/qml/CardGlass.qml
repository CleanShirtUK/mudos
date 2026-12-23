import QtQuick
import Mudos

// A card's glass bezel (Liquid): thin while it waits, thicker and tinted
// when chosen, the change eased so the glass thickens rather than jumps.
LiquidGlass {
    id: bezel
    property bool selected: false
    visible: Theme.surfaceStyle.material === "liquid"
    radius: Theme.radius + 8
    bevel: 18
    refraction: selected ? 64 : 36
    aberration: selected ? 1.1 : 0.6
    frost: 2
    shine: selected ? 1.3 : 0.8
    tint: selected ? Theme.fade(Theme.accent, 0.16) : Qt.rgba(1, 1, 1, 0.05)
    Behavior on refraction { NumberAnimation { duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
    Behavior on aberration { NumberAnimation { duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
    Behavior on shine { NumberAnimation { duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
    Behavior on tint { ColorAnimation { duration: Motion.ms(Theme.normal) } }
}
