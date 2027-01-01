import QtQuick
import QtQuick.Effects
import Mudos

// A row of chips between LT and RT: the sources of the Library and Available,
// the Store's categories. Running past an end, the chips fade there rather
// than being cut (never clip), and the chosen one is scrolled clear of the
// fade. LT/RT are the owner's keys; tapping a chip emits picked(index).
Item {
    id: bar
    property var chips: []          // [{ name }]
    property int current: 0
    signal picked(int index)
    // Keyed by name (Ui.syncKeys): chips rebuilt with new counts (an install
    // in Available) keep their delegates. A reset would send the list's
    // currentIndex to 0 behind bar.current's back, the lens on the first
    // chip and another lit.
    function keyAt(i) { return (chips[i] && chips[i].name || "") + "#" + chips.slice(0, i).filter(c => c.name === chips[i].name).length }
    function chipFor(key) { for (let i = 0; i < chips.length; i++) if (keyAt(i) === key) return chips[i]; return ({ name: "" }) }
    ListModel { id: chipModel }
    function sync() {
        Ui.syncKeys(chipModel, chips.map((c, i) => keyAt(i)))
        chipList.currentIndex = Qt.binding(() => bar.current)
    }
    onChipsChanged: sync()
    Component.onCompleted: sync()
    readonly property int tall: Theme.panes ? 60 : 52
    height: tall
    ButtonHint { id: lt; button: "lt"; anchors.verticalCenter: parent.verticalCenter }
    ListView {
        id: chipList
        // Taller than the chips by `room` above and below: drawn into a layer
        // (the faded ends), a chip's outline on the layer's edge was shaved.
        readonly property real room: 4
        anchors { left: lt.right; leftMargin: 24; right: parent.right; rightMargin: rt.width + 24
                  top: parent.top; topMargin: -room; bottom: parent.bottom; bottomMargin: -room }
        orientation: ListView.Horizontal
        spacing: 16
        // Chips running past an end fade out there instead of being cut.
        readonly property bool overflows: contentWidth > width + 1
        // In every theme: a lens in a layer finds its real place on the
        // screen (LiquidGlass.layered), so Liquid fades its ends too
        // rather than cutting a chip at the list's edge (never clip).
        layer.enabled: overflows
        layer.effect: MultiEffect {
            maskEnabled: true
            maskSource: chipFade
            maskThresholdMin: 0.5
            maskSpreadAtMin: 1.0
        }
        interactive: false
        model: chipModel
        currentIndex: bar.current
        // The chosen chip stays clear of the faded ends (12% each side),
        // scrolled there explicitly: a range without a highlight item
        // left it under the fade.
        function reveal() {
            const it = currentItem
            if (!it || !overflows) { contentX = originX; return }
            const edge = Math.round(width * 0.14)
            let x = contentX
            if (it.x - x < edge) x = it.x - edge
            if (it.x + it.width - x > width - edge) x = it.x + it.width - width + edge
            contentX = Math.max(originX, Math.min(x, originX + contentWidth - width))
        }
        onCurrentIndexChanged: Qt.callLater(reveal)
        onWidthChanged: Qt.callLater(reveal)
        onContentWidthChanged: Qt.callLater(reveal)
        Behavior on contentX { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        highlightFollowsCurrentItem: false
        // Liquid: the chosen chip's lens slides to the next one.
        readonly property bool flowing: Theme.gel.material === "liquid"
        highlight: flowing ? chipLens : null
        Component {
            id: chipLens
            FlowLens {
                target: chipList.currentItem
                sub: chipList.currentItem ? chipList.currentItem.chip : null
                live: !!chipList.currentItem
                z: 0
            }
        }
        delegate: Item {
            id: slot
            required property string key
            required property int index
            readonly property Item chip: chipBody
            height: chipList.height
            width: chipBody.width
            Rectangle {
                id: chipBody
                readonly property var modelData: bar.chipFor(slot.key)
                readonly property bool on: slot.index === bar.current
                anchors.verticalCenter: parent.verticalCenter
                height: bar.tall
                width: chipText.implicitWidth + 48
                radius: Theme.pill(height)
                color: on ? "transparent" : Theme.glass
                border.width: on ? 0 : Theme.edge
                border.color: Theme.glassRim
                Gel { anchors.fill: parent; visible: chipBody.on && !chipList.flowing }
                Text {
                    id: chipText
                    anchors.centerIn: parent
                    text: chipBody.modelData.name
                    color: chipBody.on ? Theme.selectedText : Theme.panes ? Theme.text : Theme.textDim
                    z: 1
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textSmall
                    font.weight: Theme.headingWeight
                }
                TapHandler {
                    onTapped: {
                        Ui.touchMode = true
                        bar.picked(slot.index)
                    }
                }
            }
        }
    }
    Rectangle {   // the fade: opaque in the middle, clear at an end with more chips past it
        id: chipFade
        anchors.fill: chipList
        visible: false
        layer.enabled: true
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: chipList.atXBeginning ? "white" : "transparent" }
            GradientStop { position: 0.12; color: "white" }
            GradientStop { position: 0.88; color: "white" }
            GradientStop { position: 1.0; color: chipList.atXEnd ? "white" : "transparent" }
        }
    }
    ButtonHint {
        id: rt
        button: "rt"
        anchors.verticalCenter: parent.verticalCenter
        x: Math.min(chipList.x + chipList.contentWidth + 24, parent.width - width)
    }
}
