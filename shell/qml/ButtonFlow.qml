import QtQuick
import Mudos

// Buttons in as many lines as they need (a conversation's replies). items: as
// ActionRow's. Left and right go through them in order, up and down between
// the lines; past the first line or the last, the press is the page's.
FocusScope {
    id: bar
    property var items: []
    property int currentIndex: 0
    readonly property var selected: items[currentIndex] || null
    implicitHeight: flow.height
    onItemsChanged: { following = true; currentIndex = keeper.follow(items, currentIndex); following = false }
    onCurrentIndexChanged: if (!following) keeper.chose(items[currentIndex])
    Component.onCompleted: keeper.see(items[currentIndex])
    property bool following: false
    RowKeeper { id: keeper }
    function run() {
        const item = selected
        if (!item || item.busy || keeper.tooSoon()) return
        if (item.enabled === false || !item.action) { Sounds.play("denied"); return }
        Sounds.play("confirm")
        item.action()
    }
    // The button nearest under or over this one, on the next line that way.
    function across(dir) {
        const here = keys.itemAt(currentIndex)
        let best = -1, gap = 0, line = null
        for (let i = currentIndex; here && keys.itemAt(i); i += dir) {
            const b = keys.itemAt(i)
            if (b.y === here.y) continue
            if (line === null) line = b.y
            if (b.y !== line) break
            const off = Math.abs(b.x + b.width / 2 - here.x - here.width / 2)
            if (best < 0 || off < gap) { best = i; gap = off }
        }
        return best
    }
    Keys.onPressed: (event) => {
        const side = event.key === Qt.Key_Left ? -1 : event.key === Qt.Key_Right ? 1 : 0
        const line = event.key === Qt.Key_Up ? -1 : event.key === Qt.Key_Down ? 1 : 0
        if (side) {
            if (currentIndex === 0 && side < 0 && !Nav.tiers) return
            if (items[currentIndex + side]) { currentIndex += side; Sounds.play("move") }
            else if (!event.isAutoRepeat) Sounds.play("edge")
            event.accepted = true
        } else if (line) {
            const to = across(line)
            if (to >= 0) { currentIndex = to; Sounds.play("move"); event.accepted = true }
        } else if (Buttons.is(event, Buttons.a)) { run(); event.accepted = true }
    }
    Flow {
        id: flow
        width: parent.width
        spacing: 16
        Repeater {
            id: keys
            model: bar.items.length
            Item {
                required property int index
                readonly property var it: bar.items[index] || ({})
                // 24 between buttons, 16 between lines.
                width: key.width + 8
                height: 92
                ActionButton {
                    id: key
                    text: it.text || ""
                    busy: it.busy || ""
                    available: it.enabled !== false
                    selected: bar.activeFocus && index === bar.currentIndex
                    onTapped: { bar.currentIndex = index; bar.forceActiveFocus(); bar.run() }
                }
            }
        }
    }
}
