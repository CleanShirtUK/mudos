import QtQuick
import QtQuick.Controls
import Mudos

// After onboarding, once: "Setting up your games". The daemon reads every
// store, then looks up artwork and details, then compatibility (library.build),
// with nothing else running and the game screens left alone until the end,
// when they load the whole library once. Before this the shelves rebuilt for
// every batch of games while you were still signing in, and a large RomM
// library ran the console out of memory.
FocusScope {
    id: page
    property var shell
    property var setup: ({ state: "building", stage: "stores", stores: {}, artwork: {}, games: 0 })
    focus: true

    readonly property bool done: setup.state === "done"
    readonly property string stage: setup.stage || "stores"
    readonly property var stores: {
        const out = []
        const s = setup.stores || {}
        for (const id in s) out.push(Object.assign({ id: id }, s[id]))
        return out.sort((a, b) => a.name.localeCompare(b.name))
    }
    readonly property var artwork: setup.artwork || {}
    readonly property bool canContinue: !done && stage !== "stores"
    // Why it can't tell how far the library is ("" while it can). The stores
    // stage had no way on: with the service down the player was stuck here.
    property string failed: ""
    // A store that never answers: after a while there is a way on from there too.
    property bool slow: false
    Timer { interval: 180000; running: !page.done && page.stage === "stores"; onTriggered: page.slow = true }
    readonly property bool canLeave: !done && !canContinue && (failed !== "" || slow || setup.state === "waiting")
    readonly property real progress: {
        if (done) return 1
        if (stage === "stores") {
            const all = stores.length || 1
            return 0.35 * stores.filter(s => s.state === "done" || s.state === "error").length / all
        }
        if (stage === "artwork") return artwork.total ? 0.35 + 0.55 * artwork.done / artwork.total : -1
        return 0.92
    }
    readonly property string headline: done ? qsTr("All set") : qsTr("Setting up your games")
    readonly property string detail: {
        if (done) return ""
        if (failed) return qsTr("Mudos can't see how far it is: %1").arg(failed)
        if (stage === "stores") return qsTr("Finding your games…")
        if (stage === "artwork")
            return artwork.total ? qsTr("Finding pictures and details: %1 of %2").arg(Format.number(artwork.done)).arg(Format.number(artwork.total))
                                 : qsTr("Finding pictures and details…")
        return qsTr("Checking which games run well…")
    }

    property bool gone: false
    function leave() {
        // Under another page it can't go yet: it does once it is on top again.
        if (page.gone || !page.shell || page.StackView.status !== StackView.Active) return
        page.gone = true
        page.shell.pop(page)
    }
    StackView.onActivated: if (page.done) leaveTimer.restart()
    // One question at a time, given up on after a while.
    property int question: 0         // the one waited for, 0: none
    property int asked: 0
    function ask() {
        if (page.question) return
        const mine = page.question = ++page.asked
        noAnswer.restart()
        Backend.call("library.setupStatus", {}, (r, e) => {
            if (mine !== page.question) return
            page.question = 0
            noAnswer.stop()
            page.failed = e ? String(e) : r ? "" : qsTr("no answer")
            if (!page.failed) page.setup = r
        })
    }
    Timer { id: noAnswer; interval: 15000; onTriggered: { page.question = 0; page.failed = qsTr("no answer") } }
    Component.onCompleted: ask()
    // "Done" can be said while nobody hears it (the service restarting): asked
    // now and then too, or this screen, which has no way back, stayed for good.
    Timer { interval: 5000; repeat: true; running: !page.done; onTriggered: page.ask() }
    Connections {
        target: Backend
        function onNotification(method, params) { if (method === "library.setup") { page.setup = params; page.failed = "" } }
        function onConnectedChanged() { page.question = 0; if (Backend.connected) page.ask() }
    }
    onDoneChanged: if (done) leaveTimer.start()
    Timer { id: leaveTimer; interval: 1500; onTriggered: page.leave() }

    Keys.onPressed: (event) => {
        if ((Buttons.is(event, Buttons.start) || Buttons.is(event, Buttons.a)) && page.canContinue) {
            Backend.call("library.setupContinue", {})
            page.leave()
            event.accepted = true
        } else if (page.failed && Buttons.is(event, Buttons.a)) {
            page.ask()
            event.accepted = true
        } else if (page.canLeave && (Buttons.is(event, Buttons.start) || Buttons.is(event, Buttons.b))) {
            page.leave()               // the service finishes by itself
            event.accepted = true
        } else if (Buttons.is(event, Buttons.b)) {
            event.accepted = true      // nothing behind this screen to go back to
        }
    }

    Backdrop { anchors.fill: parent }
    TopBar { visible: Theme.panes; width: parent.width; busyTitle: page.headline }

    Glass {
        anchors { fill: words; margins: -56 }
        radius: Theme.radiusLarge
        solid: true
        visible: !page.done || !Theme.panes
    }
    Column {
        id: words
        anchors.centerIn: parent
        width: Math.min(parent.width - 2 * Theme.margin, 900)
        spacing: Theme.gap

        Text {
            visible: !Theme.panes      // the bar says it
            width: parent.width
            text: page.headline
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.textLarge
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.pixelSize: Theme.textHero
            font.weight: Theme.displayWeight
        }
        Text {
            width: parent.width
            visible: !page.done
            text: qsTr("This can take a few minutes. Leave the console on.")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
            wrapMode: Text.WordWrap
        }
        Item { width: 1; height: Theme.gap }
        ProgressStrip {
            width: parent.width
            height: 10
            visible: !page.done
            value: page.failed ? 0 : page.progress
        }
        Text {
            width: parent.width
            text: page.detail
            visible: !page.done
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
        }
        Item { width: 1; height: Theme.gap / 2 }
        Repeater {
            model: page.done ? [] : page.stores.filter(s => s.games > 0 || s.state === "reading" || s.state === "error")
            Row {
                required property var modelData
                spacing: Theme.gap
                Text {
                    width: 360
                    text: modelData.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
                Text {
                    text: modelData.state === "reading" ? qsTr("Looking…")
                        : modelData.state === "error" ? qsTr("Will try again later")
                        : Format.games(modelData.games)
                    color: modelData.state === "error" ? Theme.textDim : Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                }
            }
        }
        Item { width: 1; height: Theme.gap / 2 }
        Text {
            width: parent.width
            visible: page.canContinue
            text: qsTr("You can start playing now. The pictures keep loading.")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
        }
    }
    HintBar {
        seated: !Theme.panes
        areas: false
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.panes ? rise : Theme.margin; bottomMargin: Theme.panes ? rise : 48 }
        visible: page.canContinue || page.canLeave
        hints: page.canContinue ? [{ button: "a", text: qsTr("Start playing") }]
             : (page.failed ? [{ button: "a", text: qsTr("Try again") }] : []).concat([{ button: "b", text: qsTr("Go to Home") }])
    }
}
