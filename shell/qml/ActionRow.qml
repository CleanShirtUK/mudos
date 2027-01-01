import QtQuick
import Mudos

// What a page can do, as one row of buttons: the main action first, larger.
// items: as MenuList's ([{ key, text, icon, button, subtitle, detail, busy,
// enabled, danger, action }]). A row wider than the screen moves sideways.
// `selected` is the chosen one: the page says its subtitle under the row.
FocusScope {
    id: bar
    property var items: []
    property int currentIndex: 0
    readonly property var selected: items[currentIndex] || null
    property alias settle: keeper.settle
    property bool following: false
    height: 92
    onItemsChanged: { following = true; currentIndex = keeper.follow(items, currentIndex); following = false; Qt.callLater(reveal) }
    onCurrentIndexChanged: { if (!following) keeper.chose(items[currentIndex]); Qt.callLater(reveal) }
    Component.onCompleted: keeper.see(items[currentIndex])
    RowKeeper { id: keeper }

    function reveal() {
        const b = keys.itemAt(currentIndex)
        if (!b) return
        const most = Math.max(0, view.contentWidth - view.width)
        const to = Math.max(0, Math.min(most, Math.min(b.x, Math.max(view.contentX, b.x + b.width + 2 * Theme.margin - view.width))))
        if (to !== view.contentX) { slide.stop(); slide.to = to; slide.start() }
    }
    function run() {
        const item = selected
        if (!item || item.busy || keeper.tooSoon()) return
        if (item.enabled === false || !item.action) { Sounds.play("denied"); return }
        Sounds.play("confirm")
        item.action()
    }
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const to = currentIndex + (event.key === Qt.Key_Left ? -1 : 1)
            if (to >= 0 && to < items.length) { currentIndex = to; Sounds.play("move") }
            else if (!event.isAutoRepeat) Sounds.play("edge")
            event.accepted = true
        } else if (Buttons.is(event, Buttons.a)) { run(); event.accepted = true }
    }
    NumberAnimation { id: slide; target: view; property: "contentX"; duration: Motion.moveTime; easing.type: Motion.curve }
    Flickable {
        id: view
        anchors.fill: parent
        contentWidth: row.width + 2 * Theme.margin
        contentHeight: height
        interactive: contentWidth > width
        boundsBehavior: Flickable.StopAtBounds
        Row {
            id: row
            x: Theme.margin
            height: parent.height
            spacing: Theme.panes ? 24 : 28
            Repeater {
                id: keys
                model: bar.items.length   // the buttons stay as their words change
                ActionButton {
                    required property int index
                    readonly property var it: bar.items[index] || ({})
                    anchors.verticalCenter: parent.verticalCenter
                    primary: index === 0
                    text: it.text || ""
                    detail: it.detail || ""
                    icon: it.icon || ""
                    button: it.button || ""
                    busy: it.busy || ""
                    danger: !!it.danger
                    available: it.enabled !== false
                    selected: bar.activeFocus && index === bar.currentIndex
                    onTapped: { bar.currentIndex = index; bar.forceActiveFocus(); bar.run() }
                }
            }
        }
    }
}
