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
            const it = items[menu.currentIndex]
            close()
            if (it && it.action) it.action()
            event.accepted = true
        }
    }

    Rectangle {
        id: panel
        x: root.width
        width: 620
        height: parent.height
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.fade("#000000", 0.35) }
            GradientStop { position: 0.12; color: Theme.fade("#000000", 0.7) }
            GradientStop { position: 1; color: Theme.fade("#000000", 0.8) }
        }
        Rectangle { width: 1; height: parent.height; color: Theme.fade("#ffffff", 0.35) }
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
                Text {
                    anchors { left: parent.left; leftMargin: 24; verticalCenter: parent.verticalCenter }
                    text: modelData.text
                    color: modelData.danger ? Theme.bad : Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                }
            }
        }
    }
    states: State { name: "open"; PropertyChanges { panel.x: root.width - panel.width } }
    transitions: Transition { NumberAnimation { property: "x"; duration: Motion.settleTime; easing.type: Motion.curve } }
}
