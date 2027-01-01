import QtQuick
import Mudos

// The options panel: slides in from the right edge with what can be done to
// the selected entry. Y or B closes it.
FocusScope {
    id: root
    property var items: []
    property Item returnFocus: null
    readonly property bool shown: state === "open"
    function open(list, from) {
        items = list.filter(x => x)
        returnFocus = from
        menu.currentIndex = 0
        state = "open"
        menu.forceActiveFocus()
    }
    function close() {
        state = ""
        if (returnFocus) returnFocus.forceActiveFocus()
    }
    anchors.fill: parent
    visible: panel.x < width

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) || event.key === Buttons.y || event.key === Qt.Key_Left) {
            close(); event.accepted = true
        } else if (Buttons.is(event, Buttons.a)) {
            take()
            event.accepted = true
        } else event.accepted = true
    }
    function take() {
        const it = items[menu.currentIndex]
        close()
        if (it && it.action) { Sounds.play("confirm"); it.action() }
    }

    XmbDusk {
        id: panel
        x: root.width
        width: 620
        height: parent.height
        ListView {
            id: menu
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 32 }
            height: contentHeight
            model: root.items
            interactive: false
            keyNavigationEnabled: true
            spacing: 8
            delegate: Item {
                required property var modelData
                required property int index
                width: menu.width - 32
                height: 72
                Gel { anchors.fill: parent; visible: parent.ListView.isCurrentItem; material: "glow" }
                XmbWords {
                    x: 24
                    y: (parent.height - height) / 2
                    width: parent.width - 2 * x
                    lit: parent.ListView.isCurrentItem ? 1 : 0
                    dim: 0.6
                    text: modelData.text
                    color: modelData.danger ? Theme.bad : Theme.text
                }
                TapHandler { onTapped: { menu.currentIndex = index; root.take() } }
            }
        }
    }
    states: State { name: "open"; PropertyChanges { panel.x: root.width - panel.width } }
    transitions: Transition { NumberAnimation { property: "x"; duration: Motion.reduced ? 0 : Motion.ms(480); easing.type: Easing.OutExpo } }
}
