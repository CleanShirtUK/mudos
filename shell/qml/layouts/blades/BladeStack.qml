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

    function flip(i) {
        current = Math.max(0, Math.min(count - 1, i))
        Qt.callLater(focusCurrent)
    }
    function focusCurrent() {
        // Also when the panels were just rebuilt (a name changed) and the
        // focus went with the old ones: the scope round the stack still has it.
        const held = stack.activeFocus || (stack.focus && stack.parent && stack.parent.activeFocus)
        const c = contentAt(current)
        if (c && held) c.forceActiveFocus()
    }
    onActiveFocusChanged: if (activeFocus) focusCurrent()
    onBladesChanged: Qt.callLater(focusCurrent)

    property color face: colour
    Behavior on face { ColorAnimation { duration: Theme.normal + 80 } }
    ShaderEffect {   // the open blade's face
        anchors.fill: parent
        readonly property color tint: stack.face
        readonly property real w: width
        readonly property real h: height
        property real time: 0
        NumberAnimation on time { from: 0; to: 600; duration: 600000; loops: Animation.Infinite; running: !Gamescope.gameInFront }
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
            inner: passed ? (index + 1) * stack.strip + stack.bulge
                          : stack.width - (stack.count - index) * stack.strip - stack.bulge
            Behavior on inner { NumberAnimation { duration: Theme.normal + 120; easing.type: Easing.OutCubic } }
            height: stack.height
            z: passed ? 100 - index : 100 + index
            strip: stack.strip
            bulge: stack.bulge
            labelSize: stack.labelSize
            grooveTop: stack.height * 0.07 + Math.abs(passed ? stack.current - index : index - stack.current - 1) * stack.height * 0.025
            coloured: index === stack.current
            tint: coloured && !stack.metal ? modelData.color : coloured ? "#e9edf0" : "#c6cdd2"
            label: modelData.name
        }
    }

    Item {   // the page
        id: page
        z: 300
        x: stack.page.x; y: stack.page.y
        width: stack.page.width; height: stack.page.height
        Behavior on x { NumberAnimation { duration: Theme.normal + 120; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: Theme.normal + 120; easing.type: Easing.OutCubic } }
        Rectangle {
            anchors.fill: parent
            radius: 30
            color: stack.metal ? Qt.rgba(0.05, 0.07, 0.09, 0.78) : Qt.rgba(1, 1, 1, 0.09)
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
                    GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.42) }
                    GradientStop { position: 0.45; color: Qt.rgba(1, 1, 1, 0.22) }
                    GradientStop { position: 0.75; color: Qt.rgba(1, 1, 1, 0.12) }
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
                GradientStop { position: 0; color: stack.metal ? Qt.rgba(0, 0, 0, 0.45) : Theme.fade(Qt.darker(stack.face, 1.35), 0.75) }
                GradientStop { position: 1; color: stack.metal ? Qt.rgba(0, 0, 0, 0.3) : Theme.fade(Qt.darker(stack.face, 1.15), 0.6) }
            }
            border.color: Qt.rgba(1, 1, 1, 0.22)
        }
        Text {
            x: 40
            height: stack.header
            verticalAlignment: Text.AlignVCenter
            text: stack.blades[stack.current] ? (stack.blades[stack.current].title || stack.blades[stack.current].name) : ""
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: stack.header * 0.38
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
        }
        Loader {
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
                visible: opacity > 0
                opacity: blade.open ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.normal } }
                sourceComponent: blade.modelData.component || null
                onLoaded: if (blade.open) Qt.callLater(stack.focusCurrent)
            }
        }
    }
}
