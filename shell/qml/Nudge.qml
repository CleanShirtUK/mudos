import QtQuick
import Mudos

// A level the player moves (volume, brightness, power limit). Unlike every
// other setting (Busy) it moves on the press, before the daemon answers, so
// each press counts from the last one. One call at a time, always the newest
// level; if one fails, or nothing answers, it is back at the real level.
QtObject {
    id: nudge
    property string method
    property string param
    property real actual: 0              // the daemon's last word
    property var wanted: null            // where the player has moved it, until confirmed
    readonly property real value: wanted === null ? actual : wanted
    property int patience: 30000
    signal answered(var result)          // take its new status, `actual` with it
    signal failed(string error)          // said, and the real level asked for again

    property int turn: 0
    property bool sending: false
    function set(level) {
        if (level === value) return
        wanted = level
        if (!sending) send()
    }
    function send() {
        const sent = wanted, mine = ++turn, params = {}
        params[param] = sent
        sending = true
        waiting.restart()
        Backend.call(method, params, (result, error) => {
            if (mine !== nudge.turn) return     // given up on
            waiting.stop()
            nudge.sending = false
            if (error) { nudge.wanted = null; nudge.failed(error); return }
            if (result) nudge.answered(result)
            if (nudge.wanted !== sent) nudge.send()
            else nudge.wanted = null
        })
    }
    property Timer waiting: Timer {
        interval: nudge.patience
        onTriggered: {
            nudge.turn++
            nudge.sending = false
            nudge.wanted = null
            nudge.failed(qsTr("This is taking longer than expected. You can try again."))
        }
    }
}
