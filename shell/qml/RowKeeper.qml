import QtQuick

// Keeps a menu's selection on what the player chose when its rows change
// under it (MenuList). A row with a `key` is followed to its new place. When
// it is gone, or (with `settle`) the chosen row now does something else, A is
// ignored for a moment: the press was meant for what was there before.
// No Mudos import, so shell/tests can run it alone.
QtObject {
    property int settle: 0      // ms; 0: a row may change its words freely (On, Off)
    property var key: undefined
    property string text: ""
    property real until: 0
    // The player is on this row now.
    function chose(row) { until = 0; see(row) }
    function see(row) { key = row ? row.key : undefined; text = row && row.text || "" }
    // New rows: where the selection belongs.
    function follow(rows, index) {
        let at = Math.max(0, Math.min(index, rows.length - 1)), wait = 0
        if (key !== undefined && (!rows[at] || rows[at].key !== key)) {
            const i = rows.findIndex(r => r && r.key === key)
            if (i >= 0) at = i
            else wait = 600
        }
        if (settle && text && rows[at] && rows[at].text !== text) wait = Math.max(wait, settle)
        if (wait) until = Date.now() + wait
        see(rows[at])
        return at
    }
    function tooSoon() { return Date.now() < until }
}
