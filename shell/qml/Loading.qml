import QtQuick
import Mudos

// When to show a wait: not for the first 150 ms (a short load never
// flickers), then for at least 300 ms once shown (it never blinks).
//   Loading { id: wait; active: page.loading }
//   Placeholder { visible: wait.shown }
QtObject {
    id: wait
    property bool active: false
    property bool shown: false
    property double since: 0
    onActiveChanged: {
        if (active) { holding.stop(); late.restart(); return }
        late.stop()
        if (!shown) return
        const left = 300 - (Date.now() - since)
        if (left <= 0) shown = false
        else { holding.interval = left; holding.restart() }
    }
    property Timer late: Timer {
        interval: 150
        onTriggered: { wait.shown = true; wait.since = Date.now() }
    }
    property Timer holding: Timer { onTriggered: wait.shown = false }
    Component.onCompleted: if (active) late.start()
}
