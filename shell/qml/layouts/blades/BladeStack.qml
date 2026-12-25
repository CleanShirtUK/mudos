import QtQuick
import Mudos

// Blades: the open one fills the screen in its colour, its page laid on it;
// the ones already passed stand on the left as curved metal edges, the ones
// still to come on the right, each with its name down its edge. The bumpers
// flip them, sweeping an edge across from one side to the other.
// blades: [{ name, title?, color, component? }]; a blade's content is made the
// first time it opens and kept, so coming back finds it as it was left.
FocusScope {
    id: stack
    property var blades: []
    property int current: 0
    property real strip: 72
    property real bulge: 26
    property real labelSize: 34
    property real margin: 34                   // round the page
    property real header: 118
    property real footer: 96
    property Component headerRight: null
    // Brushed metal instead of the open blade's colour (the Guide): the face
    // and the edges are metal, the page smoked glass on it.
    property bool metal: false
    readonly property int count: blades.length
    readonly property int rightCount: count - current - 1
    readonly property color colour: blades[current] ? blades[current].color : Theme.accent
    // The page between the edges, and where a blade's content goes on it.
    readonly property real leftInner: (current + 1) * strip + bulge
    readonly property real rightInner: width - rightCount * strip - (rightCount > 0 ? bulge : 0)
    readonly property rect page: Qt.rect(leftInner + margin * 0.7, margin,
                                         rightInner - leftInner - margin * (rightCount > 0 ? 1.4 : 1.7), height - 2 * margin)
    readonly property rect area: Qt.rect(page.x + 30, page.y + header + 8, page.width - 60, page.height - header - 18)
    // Looked up when asked: itemAt() does not notify as the panels are made.
    function contentAt(i) { const b = contents.itemAt(i); return b ? b.content : null }
    clip: true

    // Where blade i's edge stands, at the middle, when blade c is open.
    function innerOf(i, c) {
        return i <= c ? (i + 1) * strip + bulge : width - (count - i) * strip - bulge
    }

    // A flip, as on the original (measured from footage at 60 fps): the
    // page's content goes at once; the blade being opened sweeps across over
    // the open one, leading with its metal edge, its face pale and shaded as
    // if turned away and filling with colour as it lands: from the right in
    // about 11 frames easing out (forward), from the left in about 10 at an
    // even pace (back). On landing the page's bands appear, then its content
    // fades in over about 5 frames.
    property bool sweeping: false
    property bool forward: true
    property int sweepOld: 0
    property real sweepP: 0
    property real sweepFrom: 0
    property real sweepTo: 0
    readonly property real sweepX: sweepFrom + (sweepTo - sweepFrom) * sweepP
    property real reveal: 1
    NumberAnimation {
        id: sweepAnim
        target: stack; property: "sweepP"; from: 0; to: 1
        onFinished: stack.land()
    }
    NumberAnimation { id: revealAnim; target: stack; property: "reveal"; from: 0; to: 1; duration: 90 }
    function land() {
        sweeping = false
        focusCurrent()
        reveal = 0
        revealAnim.restart()
    }
    function flip(i) {
        i = Math.max(0, Math.min(count - 1, i))
        if (i === current) return
        if (sweeping) { sweepAnim.stop(); land() }
        const old = current
        forward = i > old
        Sounds.play(forward ? "space-right" : "space-left")
        sweepOld = old
        sweepFrom = innerOf(i, old)
        sweepTo = forward ? innerOf(i, i) : innerOf(old, i)
        sweepP = 0
        sweeping = true
        current = i
        sweepAnim.duration = forward ? 183 : 167
        sweepAnim.easing.type = forward ? Easing.OutSine : Easing.Linear
        sweepAnim.restart()
        Qt.callLater(focusCurrent)
    }
    function focusCurrent() {
        if (typeof contentAt !== "function") return   // called late, while being torn down (theme switch)
        // Also when the panels were just rebuilt (a name changed) and the
        // focus went with the old ones: the scope round the stack still has it.
        const held = stack.activeFocus || (stack.focus && stack.parent && stack.parent.activeFocus)
        const c = contentAt(current)
        if (c && held) c.forceActiveFocus()
    }
    onActiveFocusChanged: if (activeFocus) focusCurrent()
    onBladesChanged: Qt.callLater(focusCurrent)

    readonly property color face: sweeping && blades[sweepOld] ? blades[sweepOld].color : colour
    ShaderEffect {   // the open blade's face
        anchors.fill: parent
        readonly property color tint: stack.face
        readonly property real w: width
        readonly property real h: height
        property real time: faceClock.value
        AmbientClock { id: faceClock; rate: 1; period: 600 }
        fragmentShader: stack.metal ? "qrc:/shaders/bladesmetal.frag.qsb" : "qrc:/shaders/bladesurface.frag.qsb"
    }

    Repeater {
        model: stack.blades
        BladeEdge {
            required property var modelData
            required property int index
            readonly property bool passed: index <= stack.current
            rightSide: !passed
            // left: the first blade outermost; right: the last
            inner: stack.innerOf(index, stack.current)
            // the one sweeping across (forward), or the one it covers (back)
            visible: !(stack.sweeping && (stack.forward ? index === stack.current : index === stack.sweepOld))
            height: stack.height
            z: passed ? 100 - index : 100 + index
            strip: stack.strip
            bulge: stack.bulge
            labelSize: stack.labelSize
            grooveTop: stack.height * 0.07 + Math.abs(passed ? stack.current - index : index - stack.current - 1) * stack.height * 0.025
            coloured: index === (stack.sweeping && stack.forward ? stack.sweepOld : stack.current)
            tint: coloured && !stack.metal ? modelData.color : coloured ? "#e9edf0" : "#c6cdd2"
            label: modelData.name
        }
    }

    Item {   // the blade sweeping across: its face, then its leading edge
        id: sheet
        visible: stack.sweeping
        z: 90
        readonly property real far: stack.forward
            ? (stack.current < stack.count - 1 ? stack.innerOf(stack.current + 1, stack.current) + stack.bulge : stack.width)
            : stack.innerOf(stack.current, stack.current) - stack.bulge
        x: stack.forward ? stack.sweepX : far
        width: Math.max(0, stack.forward ? far - stack.sweepX : stack.sweepX - far)
        height: stack.height
        ShaderEffect {
            anchors.fill: parent
            readonly property color tint: stack.colour
            readonly property real w: width
            readonly property real h: height
            readonly property real time: 0
            fragmentShader: stack.metal ? "qrc:/shaders/bladesmetal.frag.qsb" : "qrc:/shaders/bladesurface.frag.qsb"
        }
        Rectangle {   // turned away from the light: pale, shaded below
            anchors.fill: parent
            // turned furthest at the start; flat (and in full colour) on landing
            opacity: Math.pow(1 - stack.sweepP, 0.6)
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(1, 0.97, 0.92, 0.62) }
                GradientStop { position: 0.5; color: Qt.rgba(1, 0.97, 0.92, 0.42) }
                GradientStop { position: 0.8; color: Qt.rgba(0.35, 0.3, 0.25, 0.30) }
                GradientStop { position: 1.0; color: Qt.rgba(0.1, 0.08, 0.05, 0.65) }
            }
        }
    }
    BladeEdge {
        visible: stack.sweeping
        z: 91
        rightSide: stack.forward
        inner: stack.sweepX
        reach: stack.strip * 0.8 + shadowW
        height: stack.height
        strip: stack.strip
        bulge: stack.bulge
        grooveTop: stack.height * 2
        tint: "#d3d9dd"
    }

    Item {   // the page
        id: page
        z: 300
        x: stack.page.x; y: stack.page.y
        width: stack.page.width; height: stack.page.height
        visible: !stack.sweeping
        Rectangle {
            anchors.fill: parent
            radius: 30
            color: stack.metal ? Qt.rgba(0.05, 0.07, 0.09, 0.78)
                 : Theme.fade(Qt.darker(stack.colour, 5), 0.6)   // smoked, so white words read on any blade
            border.color: Qt.rgba(1, 1, 1, 0.38)
            border.width: 2
        }
        Item {   // the header band: a raised, glossy strip
            width: parent.width; height: stack.header
            clip: true
            Rectangle {
                width: parent.width; height: parent.height + 40
                radius: 30
                gradient: Gradient {
                    GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.24) }
                    GradientStop { position: 0.45; color: Qt.rgba(1, 1, 1, 0.10) }
                    GradientStop { position: 0.75; color: Qt.rgba(1, 1, 1, 0.05) }
                }
                border.color: Qt.rgba(1, 1, 1, 0.5)
                border.width: 2
            }
            Rectangle { y: parent.height - 2; x: 18; width: parent.width - 36; height: 2; color: Qt.rgba(0, 0, 0, 0.12) }
        }
        Rectangle {   // the footer band, sunk a little
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 10 }
            height: stack.footer
            radius: 24
            gradient: Gradient {
                GradientStop { position: 0; color: stack.metal ? Qt.rgba(0, 0, 0, 0.45) : Theme.fade(Qt.darker(stack.face, 2.4), 0.8) }
                GradientStop { position: 1; color: stack.metal ? Qt.rgba(0, 0, 0, 0.3) : Theme.fade(Qt.darker(stack.face, 2), 0.7) }
            }
            border.color: Qt.rgba(1, 1, 1, 0.22)
        }
        Column {
            readonly property var activeBlade: stack.blades[stack.current] || null
            readonly property string sub: activeBlade && activeBlade.subtitle ? activeBlade.subtitle : ""
            readonly property bool hasSub: sub !== ""
            x: 40
            width: Math.max(0, headerSide.x - 80)   // clear of the status
            y: hasSub ? Math.round((stack.header - implicitHeight) / 2) : 0
            height: hasSub ? implicitHeight : stack.header
            spacing: 2
            Text {
                width: parent.width
                height: parent.hasSub ? undefined : parent.height
                verticalAlignment: parent.hasSub ? Text.AlignTop : Text.AlignVCenter
                fontSizeMode: Text.Fit
                minimumPixelSize: Theme.textBody
                wrapMode: Text.WordWrap
                maximumLineCount: parent.hasSub ? 1 : 2
                elide: Text.ElideRight
                text: parent.activeBlade ? (parent.activeBlade.title || parent.activeBlade.name) : ""
                textFormat: Text.PlainText
                color: "white"
                font.family: Theme.displayFont
                font.pixelSize: parent.hasSub ? Math.round(stack.header * 0.34) : stack.header * 0.38
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
            }
            Text {
                visible: parent.hasSub
                width: parent.width
                elide: Text.ElideRight
                text: parent.sub
                textFormat: Text.PlainText
                color: Qt.rgba(1, 1, 1, 0.85)
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
            }
        }
        Loader {
            id: headerSide
            anchors { right: parent.right; rightMargin: 40; verticalCenter: parent.top; verticalCenterOffset: stack.header / 2 }
            sourceComponent: stack.headerRight
        }
    }

    Repeater {
        id: contents
        model: stack.blades
        Item {
            id: blade
            required property var modelData
            required property int index
            readonly property bool open: index === stack.current
            property bool made: open
            onOpenChanged: if (open) made = true
            readonly property Item content: loader.item
            z: 301
            x: stack.area.x; y: stack.area.y
            width: stack.area.width; height: stack.area.height
            Loader {
                id: loader
                anchors.fill: parent
                active: blade.made && !!blade.modelData.component
                // hidden by opacity, not visibility: that would take its focus
                visible: blade.open
                opacity: stack.sweeping ? 0 : stack.reveal
                sourceComponent: blade.modelData.component || null
                onLoaded: if (blade.open) Qt.callLater(stack.focusCurrent)
            }
        }
    }
}
