pragma Singleton
import QtQuick
import Mudos

// What the console is doing right now because the player asked, by name
// ("wifi", "install:steam:620"). A control shows Busy.text(name) from the
// moment it is pressed, wherever that action appears; while it is busy a
// second press does nothing. Nothing here says that something worked: that
// is only ever said from the daemon's answer.
QtObject {
    id: busy
    property var active: ({})          // name -> { id, text, until, recheck, checked }
    property int lastId: 0
    readonly property int patience: 30000
    property int recheckPatience: 10000
    signal message(string text, string kind)   // Main.qml says it

    function on(name) { return !!active[name] }
    function text(name) { return active[name] ? active[name].text : "" }
    // Which one of several (the network being joined), as given in opts.about.
    function about(name) { return active[name] ? active[name].about : "" }
    function holds(name, id) { return !!active[name] && active[name].id === id }

    // Returns the action's id, or 0 when it is under way already.
    // opts.limit: ms before it is given up on. opts.recheck(finish): asks what
    // really happened first (the control stays busy until finish(settled) is
    // called; settled true: it did happen, nothing more to say), however long that takes.
    function begin(name, text, opts) {
        if (on(name)) return 0
        const o = opts || {}
        const id = ++lastId
        put(name, { id: id, text: text, about: o.about || "", limit: o.limit || patience, until: Date.now() + (o.limit || patience),
                    recheck: o.recheck || null, checked: false })
        return id
    }
    // On to its next part: new words, and its time starts again.
    function say(name, id, text) {
        if (!holds(name, id)) return
        const a = active[name]
        put(name, Object.assign({}, a, { text: text, until: Date.now() + a.limit, checked: false }))
    }
    function end(name, id) {
        if (!holds(name, id)) return false
        put(name, null)
        return true
    }
    // One call to the daemon, start to finish. done(result) runs only when it
    // worked. An error, the connection lost included, is said unless
    // opts.failed(error) takes it.
    function run(name, text, method, params, done, opts) {
        const id = begin(name, text, opts)
        if (!id) return false
        call(name, id, method, params, done, opts)
        return true
    }
    // The same for an action already begun (its last part).
    function call(name, id, method, params, done, opts) {
        const failed = opts && opts.failed
        Backend.call(method, params, (result, error) => {
            end(name, id)
            if (on(name)) return       // given up on, and asked again since: that one's answer counts
            if (!error) { if (done) done(result) }
            else if (failed) failed(error)
            else message(error, "bad")
        })
    }
    // Several reads at once; done([results], null where one failed).
    function gather(calls, done) {
        const out = []
        let left = calls.length
        calls.forEach((c, i) => Backend.call(c[0], c[1], (r, e) => {
            out[i] = e ? null : r
            if (--left === 0) done(out)
        }))
    }

    function put(name, value) {
        const next = Object.assign({}, active)
        if (value) next[name] = value; else delete next[name]
        active = next
    }
    function giveUp(name, id, settled) {
        if (end(name, id) && !settled) message(qsTr("This is taking longer than expected. You can try again."), "warn")
    }
    property Timer clock: Timer {
        interval: 500
        repeat: true
        running: Object.keys(busy.active).length > 0
        onTriggered: {
            const now = Date.now()
            for (const name of Object.keys(busy.active)) {
                const a = busy.active[name]
                if (!a || now < a.until) continue
                if (a.recheck && !a.checked) {
                    busy.put(name, Object.assign({}, a, { checked: true, until: now + busy.recheckPatience }))
                    a.recheck(settled => busy.giveUp(name, a.id, settled))
                } else if (a.recheck) {
                    // Not even that is answered: said once, and still busy until
                    // it is (or the connection goes), so nothing starts twice.
                    busy.put(name, Object.assign({}, a, { until: Infinity }))
                    busy.message(qsTr("The console is slow to answer. Still waiting."), "warn")
                } else busy.giveUp(name, a.id, false)
            }
        }
    }
}
