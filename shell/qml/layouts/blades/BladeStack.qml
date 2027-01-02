import QtQuick
import Mudos

// Blades: the open one fills the screen in its colour; the ones already passed
// stand at the left as curved strips of metal, the ones still to come at the
// right, each with its name down its tab. Turning to another sweeps its page
// across over the open one. `away`: all of them slide off both sides, and the
// open page has the screen (a page opened from a blade).
// Motion measured from the original's own footage at 60 frames a second.
//   blades: [{ name, color }]
Item {
    id: stack
    property var blades: []
    property int current: 0
    property real strip: 58
    property real bulge: 44
    property real bezel: 52
    property bool away: false
    readonly property int count: blades.length
    readonly property color colour: blades[current] ? blades[current].color : Theme.accent
    // The open page between the strips, where they bow in furthest.
    readonly property rect page: Qt.rect(innerOf(current, current), 0, innerOf(current + 1, current) - innerOf(current, current), height)
    // Nothing is moving: what is on the page can show.
    readonly property bool still: !sweeping && !slide.running
    clip: true

    // Where blade i's inner side stands when blade c is open.
    function innerOf(i, c) { return i <= c ? bezel + (i + 1) * strip : width - bezel - (count - i) * strip }

    // ---- sliding off ------------------------------------------------------------
    property real gone: 0
    readonly property real offLeft: -gone * (innerOf(current, current) + bulge + 30)
    readonly property real offRight: gone * (width - innerOf(current + 1, current) + bulge + 30)
    onAwayChanged: {
        slide.stop()
        if (Motion.reduced || sweeping) { gone = away ? 1 : 0; return }
        slide.to = away ? 1 : 0
        slide.easing.type = away ? Easing.InQuad : Easing.OutCubic   // off ever faster, back in gently
        slide.start()
    }
    NumberAnimation { id: slide; target: stack; property: "gone"; duration: Motion.ms(stack.away ? 290 : 330) }

    // ---- turning ----------------------------------------------------------------
    property bool sweeping: false
    property bool forward: true
    property int sweepOld: 0
    property real sweepP: 0
    property real sweepFrom: 0
    property real sweepTo: 0
    readonly property real sweepX: sweepFrom + (sweepTo - sweepFrom) * sweepP
    property real bands: 1
    NumberAnimation {
        id: sweepAnim
        target: stack; property: "sweepP"; from: 0; to: 1
        duration: Motion.ms(190); easing.type: Easing.InOutSine
        onFinished: stack.land()
    }
    NumberAnimation { id: bandsIn; target: stack; property: "bands"; from: 0; to: 1; duration: Motion.ms(50) }
    function land() { sweeping = false; bandsIn.restart() }
    function flip(i) {
        i = Math.max(0, Math.min(count - 1, i))
        if (i === current) return
        if (sweeping) { sweepAnim.stop(); land() }
        const old = current
        forward = i > old
        sweepOld = old
        sweepFrom = innerOf(i, old)
        sweepTo = forward ? innerOf(i, i) : innerOf(old, i)
        sweepP = 0
        slide.stop()
        gone = 0
        sweeping = true
        current = i
        if (Motion.reduced) land(); else sweepAnim.restart()
    }

    readonly property color face: sweeping && blades[sweepOld] ? blades[sweepOld].color : colour
    BladePage {   // the open blade
        anchors.fill: parent
        tint: stack.face
        sideL: stack.page.x + stack.offLeft - (stack.sweeping ? stack.width : 0)
        sideR: stack.page.x + stack.page.width + stack.offRight + (stack.sweeping ? stack.width : 0)
        leftBow: -stack.bulge
        rightBow: stack.bulge
        bands: stack.sweeping ? 0 : stack.bands
        // The light stays in the middle of the page, wherever that is.
        centre: stack.sweeping ? stack.width / 2 : (sideL + sideR) / 2
    }
    BladePage {   // the one turning over it, its metal edge first
        visible: stack.sweeping
        z: 90
        anchors.fill: parent
        tint: stack.colour
        readonly property real lean: stack.bulge * (1 - 2 * stack.sweepP)
        sideL: stack.forward ? stack.sweepX : -stack.width
        sideR: stack.forward ? 2 * stack.width : stack.sweepX
        leftBow: lean
        rightBow: -lean
        bands: 0
        lip: stack.forward ? -1 : 1
        pale: Math.pow(1 - stack.sweepP, 0.7)
    }

    BladeEdge {   // past the last blade, as at the left: plain metal, with no name
        rightSide: true
        plain: true
        inner: stack.width - stack.bezel + stack.offRight
        visible: stack.gone < 1
        height: stack.height
        z: 100 + stack.count
        strip: stack.strip
        bulge: stack.bulge
        tint: "#b0b3bc"
        glow: stack.face
    }
    Repeater {
        model: stack.blades
        BladeEdge {
            required property var modelData
            required property int index
            readonly property bool passed: index <= stack.current
            rightSide: !passed
            inner: stack.innerOf(index, stack.current) + (passed ? stack.offLeft : stack.offRight)
            // not the one turning (forward), or the one it covers (back)
            visible: !(stack.sweeping && (stack.forward ? index === stack.current : index === stack.sweepOld)) && stack.gone < 1
            height: stack.height
            z: passed ? 100 - index : 100 + index
            strip: stack.strip
            bulge: stack.bulge
            tabTop: 176 + Math.abs(passed ? stack.current - index : index - stack.current) * 15
            coloured: index === (stack.sweeping && stack.forward ? stack.sweepOld : stack.current)
            tint: coloured ? modelData.color : "#b0b3bc"
            glow: stack.face
            label: modelData.name
        }
    }
}
