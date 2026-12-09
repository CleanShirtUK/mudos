import QtQuick
import Mudos

// Panels stacked edge to edge: the open one wide, the rest showing only their
// edge with their name up it. The bumpers flip them; a flip slides the next
// panel over the last, like turning a page.
// blades: [{ name, color, component }]; a blade's content is made the first
// time it opens and kept, so coming back finds it as it was left.
FocusScope {
    id: stack
    property var blades: []
    property int current: 0
    property real strip: 58
    readonly property int count: blades.length
    readonly property real wide: width - (count - 1) * strip
    // Looked up when asked: itemAt() does not notify as the panels are made.
    function contentAt(i) { const b = repeater.itemAt(i); return b ? b.content : null }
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

    Repeater {
        id: repeater
        model: stack.blades
        Item {
            id: blade
            required property var modelData
            required property int index
            readonly property bool open: index === stack.current
            property bool made: open
            onOpenChanged: if (open) made = true
            readonly property Item content: loader.item
            x: index <= stack.current ? index * stack.strip : stack.width - (stack.count - index) * stack.strip
            Behavior on x { NumberAnimation { duration: Theme.normal + 80; easing.type: Easing.OutCubic } }
            width: stack.wide
            height: stack.height
            z: index

            Rectangle {   // the panel
                anchors.fill: parent
                radius: 6
                gradient: Gradient {
                    GradientStop { position: 0.0; color: Qt.lighter(blade.modelData.color, 1.22) }
                    GradientStop { position: 0.35; color: blade.modelData.color }
                    GradientStop { position: 1.0; color: Qt.darker(blade.modelData.color, 1.35) }
                }
                Rectangle {   // a sheen across the top, as on lacquered plastic
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 2 }
                    height: parent.height * 0.22
                    radius: 6
                    gradient: Gradient {
                        GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.28) }
                        GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
                    }
                }
                Rectangle {   // the edge, shaded where it lies on the panel before it
                    width: 10; height: parent.height
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.35) }
                        GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0) }
                    }
                }
                Rectangle { x: 1; width: 1; height: parent.height; color: Qt.rgba(1, 1, 1, 0.45) }
            }
            Text {   // the name up the edge
                visible: !blade.open
                width: stack.height - 80
                // Turned up the edge about its top left corner: it then runs
                // from y upwards, so y is where its foot goes.
                x: stack.strip / 2 - height / 2
                y: 40 + width
                rotation: -90
                transformOrigin: Item.TopLeft
                horizontalAlignment: Text.AlignRight
                text: blade.modelData.name
                color: "white"
                font.family: Theme.displayFont
                font.pixelSize: 30
                font.weight: Font.DemiBold
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
            }
            Text {   // the name across the top of the open blade
                visible: blade.open
                x: 52; y: 26
                text: blade.modelData.name
                color: "white"
                font.family: Theme.displayFont
                font.pixelSize: Theme.textTitle
                font.weight: Font.Bold
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
            }
            Loader {
                id: loader
                anchors.fill: parent
                active: blade.made
                visible: blade.open
                opacity: blade.open ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.normal } }
                sourceComponent: blade.modelData.component
                onLoaded: if (blade.open) Qt.callLater(stack.focusCurrent)
            }
        }
    }
}
