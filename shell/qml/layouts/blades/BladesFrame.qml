import QtQuick
import Mudos

// A settings page is one more blade, laid open over the console's: the
// console's edge on the left, the page's own in its colour, its name across
// the header.
Item {
    id: frame
    property var page
    readonly property var parentSpace: page && page.shell && page.shell.homePage ? page.shell.homePage.currentSpace : null
    readonly property string backName: parentSpace && parentSpace.name ? parentSpace.name : "mudos"
    readonly property color color: parentSpace && parentSpace.color ? parentSpace.color : ((Theme.t.blades || {}).page || "#5f7f99")
    readonly property rect area: Qt.rect(stack.area.x, stack.area.y + 16, stack.area.width, stack.area.height - stack.footer - 16)

    BladeStack {
        id: stack
        anchors.fill: parent
        current: 1
        headerRight: Component { BladesBrand {} }
        blades: [
            { name: frame.backName, color: frame.color },
            { name: frame.page ? frame.page.title : "", subtitle: frame.page ? frame.page.subtitle : "", color: frame.color },
        ]
    }
    HintBar {
        z: 400
        pill: false
        anchors { right: parent.right; rightMargin: parent.width - stack.page.x - stack.page.width + 36 }
        y: stack.page.y + stack.page.height - 10 - stack.footer / 2 - height / 2
        hints: frame.page ? frame.page.shownHints : []
    }
}
