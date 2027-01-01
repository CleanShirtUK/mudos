import QtQuick
import Mudos

// The selection as one block that slides from choice to choice (Liquid): glass
// on a page (`slab`), flat on what is glass itself: quick, on the console's one curve (Motion.curve), landing exactly
// with no stretch, overshoot or wobble.
//
// Put it beside its targets, in their parent: as a ListView's or GridView's
// `highlight` (highlightFollowsCurrentItem: false) it scrolls with them.
//   highlight: FlowLens { target: list.currentItem; live: list.activeFocus }
Item {
    id: lens
    property Item target: null
    property bool live: true
    property real pad: 0          // past the target's edges, all round
    property real grow: 1         // the target's own scale when chosen
    // The glass.
    property real radius: Math.min(width, height) / 2
    property real bevel: Math.min(24, Math.min(width, height) / 2)
    property real refraction: 24
    property real aberration: 0.25
    property real frost: 2
    property real shine: 1.1
    property color tint: Theme.fade(Theme.accent, 0.5)
    property real hollow: 0
    property bool slab: false
    property alias glass: glassItem
    default property alias content: extra.data

    // The thing inside the target to wrap, when it is not the whole of it
    // (a card in its delegate's slot).
    property Item sub: null
    readonly property Item box: sub || target
    // Extra offset of the box (a card still settling on its entrance): the
    // lens rides it exactly.
    property real shiftY: 0
    readonly property real bx: target ? target.x + (sub ? sub.x : 0) : 0
    readonly property real by: target ? target.y + (sub ? sub.y : 0) : 0
    // Where it is going.
    readonly property real tx: box ? bx + box.width * (1 - grow) / 2 - pad : 0
    readonly property real ty: box ? by + box.height * (1 - grow) / 2 - pad : 0
    readonly property real tw: box ? box.width * grow + 2 * pad : 0
    readonly property real th: box ? box.height * grow + 2 * pad : 0
    // Where it is.
    property real l: 0
    property real t: 0
    property real w: 0
    property real h: 0
    property bool flowing: false
    function aim() { if (target) { l = tx; t = ty; w = tw; h = th } }
    onTxChanged: aim()
    onTyChanged: aim()
    onTwChanged: aim()
    onThChanged: aim()
    component Slide: NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve }
    Behavior on l { enabled: lens.flowing; Slide {} }
    Behavior on t { enabled: lens.flowing; Slide {} }
    Behavior on w { enabled: lens.flowing; Slide {} }
    Behavior on h { enabled: lens.flowing; Slide {} }
    x: l
    y: t + shiftY
    width: Math.max(0, w)
    height: Math.max(0, h)

    // Still on its way to the target (within 3 px it has landed).
    readonly property bool moving: flowing && (Math.abs(l - tx) > 3 || Math.abs(t - ty) > 3
                                               || Math.abs(w - tw) > 3 || Math.abs(h - th) > 3)

    visible: opacity > 0.01 && !!target
    opacity: live ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }

    // Always starts directly on the focused tile (no cross-screen handoff or
    // off-screen flight); slides only within the same list, grid or bar.
    function begin() {
        flowing = false
        aim()
        settle.restart()
    }
    // Starts sliding a moment later, once laid out. A timer, not callLater: it
    // goes with the lens if its shelf is removed first (a regroup).
    Timer {
        id: settle
        interval: 0
        onTriggered: { lens.aim(); lens.flowing = true }
    }
    onLiveChanged: if (live) begin()
    onTargetChanged: if (!flowing && target) begin()
    Component.onCompleted: if (target) begin()

    LiquidGlass {
        id: glassItem
        visible: !lens.slab
        flat: true
        anchors.fill: parent
        radius: lens.radius
        bevel: lens.bevel
        refraction: lens.refraction
        aberration: lens.aberration
        frost: lens.frost
        shine: lens.shine
        tint: lens.tint
        hollow: lens.hollow
    }
    Loader {
        anchors.fill: parent
        active: lens.slab
        sourceComponent: GlassBlock { radius: lens.radius; tint: lens.tint }
    }
    Item { id: extra; anchors.fill: parent }
}
