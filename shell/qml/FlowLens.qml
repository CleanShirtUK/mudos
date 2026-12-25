import QtQuick
import Mudos

// The selection as one piece of liquid glass that flows from choice to
// choice (Liquid's tab bar was the first): each edge is on its own spring,
// the edge in front quicker than the one behind, so the lens stretches as it
// goes, thins a little across (a drop keeps its volume) and settles with a
// wobble. It never fades out in one place and in at another.
//
// Put it beside its targets, in their parent: as a ListView's or GridView's
// `highlight` (highlightFollowsCurrentItem: false) it scrolls with them.
//   highlight: FlowLens { target: list.currentItem; live: list.activeFocus }
// When a lens takes over from another (the focus moves to the next shelf),
// it starts where that one was and flows across (Motion.lensRect).
Item {
    id: lens
    property Item target: null
    property bool live: true
    property bool handoff: true
    property real pad: 0          // past the target's edges, all round
    property real grow: 1         // the target's own scale when chosen
    property real squash: 0.35    // how much it thins across while stretched
    // The glass.
    property real radius: Math.min(width, height) / 2
    property real bevel: Math.min(44, Math.min(width, height) / 2)
    property real refraction: 46
    property real aberration: 0.8
    property real frost: 2
    property real shine: 1.3
    property color tint: Theme.fade(Theme.accent, 0.38)
    property real hollow: 0
    property alias glass: glassItem
    default property alias content: extra.data

    // The thing inside the target to wrap, when it is not the whole of it
    // (a card in its delegate's slot).
    property Item sub: null
    readonly property Item box: sub || target
    readonly property var sp: Motion.springs.lens
    // Extra offset of the box (a card still sliding in on its entrance).
    property real shiftX: 0
    property real shiftY: 0
    // The shift is not sprung: the lens rides a card's entrance exactly
    // (sprung, it lagged half a card behind cards sliding in with their space).
    readonly property real bx: target ? target.x + (sub ? sub.x : 0) : 0
    readonly property real by: target ? target.y + (sub ? sub.y : 0) : 0
    readonly property real tx: box ? bx + box.width * (1 - grow) / 2 - pad : 0
    readonly property real ty: box ? by + box.height * (1 - grow) / 2 - pad : 0
    readonly property real tw: box ? box.width * grow + 2 * pad : 0
    readonly property real th: box ? box.height * grow + 2 * pad : 0
    // The edges, each sprung.
    property real l: 0
    property real r: 0
    property real t: 0
    property real b: 0
    property bool goingRight: true
    property bool goingDown: true
    property bool flowing: false
    function aim() {
        if (!target) return
        if (!flowing) { l = tx; r = tx + tw; t = ty; b = ty + th; return }
        goingRight = tx + tw / 2 >= (l + r) / 2
        goingDown = ty + th / 2 >= (t + b) / 2
        l = tx; r = tx + tw; t = ty; b = ty + th
    }
    onTxChanged: aim()
    onTyChanged: aim()
    onTwChanged: aim()
    onThChanged: aim()
    // The edge in front (lead) is stiffer than the one behind (trail).
    Behavior on l { enabled: lens.flowing && !Motion.pouring; SpringAnimation { spring: Motion.spring(lens.goingRight ? lens.sp.trail : lens.sp.lead); damping: Motion.damping(lens.sp.damping); epsilon: 0.2 } }
    Behavior on r { enabled: lens.flowing && !Motion.pouring; SpringAnimation { spring: Motion.spring(lens.goingRight ? lens.sp.lead : lens.sp.trail); damping: Motion.damping(lens.sp.damping); epsilon: 0.2 } }
    Behavior on t { enabled: lens.flowing && !Motion.pouring; SpringAnimation { spring: Motion.spring(lens.goingDown ? lens.sp.trail : lens.sp.lead); damping: Motion.damping(lens.sp.damping); epsilon: 0.2 } }
    Behavior on b { enabled: lens.flowing && !Motion.pouring; SpringAnimation { spring: Motion.spring(lens.goingDown ? lens.sp.lead : lens.sp.trail); damping: Motion.damping(lens.sp.damping); epsilon: 0.2 } }

    // The edges as drawn: never narrower than 80% of the target's size (the
    // trailing edge overshooting the leading one after a long flight folded
    // the lens into a thin bar), widened about their middle.
    readonly property real dw: Math.max(r - l, tw * 0.8)
    readonly property real dh: Math.max(b - t, th * 0.8)
    readonly property real dl: (l + r - dw) / 2
    readonly property real dt: (t + b - dh) / 2
    // Stretched one way, a little thinner the other.
    readonly property real stretchX: tw > 0 ? Math.max(1, dw / tw) : 1
    readonly property real stretchY: th > 0 ? Math.max(1, dh / th) : 1
    readonly property real thinX: dw * (1 - 1 / stretchY) * squash / 2
    readonly property real thinY: dh * (1 - 1 / stretchX) * squash / 2
    x: dl + thinX + shiftX
    y: dt + thinY + shiftY
    width: Math.max(0, dw - 2 * thinX)
    height: Math.max(0, dh - 2 * thinY)

    // Still on its way to the target (any edge not there yet).
    // (Within 3 px it has landed: the springs' last small wobble does not count.)
    readonly property bool moving: flowing && (Math.abs(l - tx) > 3 || Math.abs(r - tx - tw) > 3
                                               || Math.abs(t - ty) > 3 || Math.abs(b - ty - th) > 3)
    // How fast it is going sideways (px/s, smoothed): cards lean with it.
    property real velocity: 0
    property real lastX: 0
    readonly property bool leaning: visible && (Math.abs(l - tx) > 0.5 || Math.abs(r - tx - tw) > 0.5 || Math.abs(velocity) > 2)
    onLeaningChanged: Qt.callLater(() => speed.running = leaning)   // not at once: its first frame changes velocity, which is asked here
    FrameAnimation {
        id: speed
        onTriggered: {
            const cx = (lens.l + lens.r) / 2
            const v = frameTime > 0 ? (cx - lens.lastX) / frameTime : 0
            lens.velocity = lens.velocity * 0.7 + v * 0.3
            if (Math.abs(lens.velocity) < 2 && Math.abs(v) < 2) lens.velocity = 0
            lens.lastX = cx
        }
        onRunningChanged: if (running) lens.lastX = (lens.l + lens.r) / 2
    }

    // Comes and goes by its strength, not by blinking.
    visible: opacity > 0.01 && !!target
    opacity: live ? 1 : 0
    // Handing over (Motion.full), it goes at once: the next lens is it, moving on.
    Behavior on opacity { NumberAnimation { duration: lens.live || !Motion.full ? Motion.ms(Theme.fast) : 0 } }

    // Taking over from the lens that had the focus: start where it was.
    function begin() {
        flowing = false
        if (handoff && Motion.full && !Motion.lensCut && parent && Motion.lensRect.width > 0 && Date.now() - Motion.lensAt < 1500) {
            const p = parent.mapFromItem(null, Motion.lensRect.x, Motion.lensRect.y)
            const q = parent.mapFromItem(null, Motion.lensRect.x + Motion.lensRect.width,
                                         Motion.lensRect.y + Motion.lensRect.height)
            l = p.x - shiftX; r = q.x - shiftX; t = p.y - shiftY; b = q.y - shiftY
        } else if (Motion.full && parent && Motion.lensEntry !== 0 && Date.now() - Motion.lensEntryAt < 900
                   && Window.window) {
            // A space coming in: from just past the edge it comes from.
            const edge = Motion.lensEntry > 0 ? Window.window.width + 40 : -40
            const e = parent.mapFromItem(null, edge, 0).x
            l = Motion.lensEntry > 0 ? e : e - tw; r = l + tw; t = ty; b = ty + th
            Motion.lensEntry = 0
        } else {
            l = tx; r = tx + tw; t = ty; b = ty + th
        }
        settle.restart()
    }
    // Starts flowing a moment later, once laid out. A timer, not callLater: it
    // goes with the lens if its shelf is removed first (a regroup).
    Timer {
        id: settle
        interval: 0
        onTriggered: { lens.flowing = true; lens.aim() }
    }
    onLiveChanged: if (live) begin(); else store()
    onTargetChanged: if (!flowing && target) begin()
    Component.onCompleted: if (target) begin()
    // While it has the focus, others may take over from here.
    function keep() { if (live) store() }
    function store() {
        if (!Window.window || width <= 0) return
        const p = mapToItem(null, 0, 0), q = mapToItem(null, width, height)
        Motion.lensRect = Qt.rect(p.x, p.y, q.x - p.x, q.y - p.y)
        Motion.lensAt = Date.now()
    }
    onXChanged: keep()
    onYChanged: keep()
    onWidthChanged: keep()

    LiquidGlass {
        id: glassItem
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
    Item { id: extra; anchors.fill: parent }

    // Motion blur at speed (a space's lens flying in, a quick run along a
    // row): the glass is drawn smeared along its way, by as much as it moves
    // in about a frame, and sharp again as it slows.
    readonly property real smear: Motion.full ? Math.min(70, Math.abs(velocity) / 60 * 0.8) : 0
    readonly property bool blurring: smear > 6 && visible
    readonly property real blurPad: 48
    ShaderEffectSource {
        id: shot
        sourceItem: lens.blurring ? glassItem : null
        hideSource: lens.blurring
        live: true
        visible: false
        sourceRect: Qt.rect(-lens.blurPad, 0, lens.width + 2 * lens.blurPad, lens.height)
    }
    ShaderEffect {
        visible: lens.blurring
        x: -lens.blurPad; width: lens.width + 2 * lens.blurPad; height: lens.height
        property var source: shot
        property real amount: lens.smear / Math.max(1, width)
        fragmentShader: "qrc:/shaders/motionblur.frag.qsb"
    }
}
