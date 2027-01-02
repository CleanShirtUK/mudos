import QtQuick
import Mudos

// BC-250 tuning tests (graphics cores, speeds, the spare processor cores) on
// their own full screen while they run, over everything else: what is being
// tested, a real progress bar, the temperatures, and B to stop. Home is not
// usable meanwhile (a game started now would be part of the test). A test on
// its own closes the screen when it ends, its result left as a toast; guided
// tuning (test.guide, run by the daemon, after a restart too) shows each
// part's step and ends on its results, kept until A. (Backlog F2.)
FocusScope {
    id: root
    property var shell
    property var test: ({})
    property var sensors: ({})
    readonly property bool running: !!(test && test.running)
    readonly property var guide: test && test.guide ? test.guide : null
    readonly property bool results: !!(guide && guide.done && !running)
    property bool tookFocus: false

    visible: running || !!(guide && guide.active) || results
    z: 850

    readonly property var titles: ({
        "cu-unlock": qsTr("Testing graphics cores"),
        "auto-oc": qsTr("Testing speeds"),
        "cores": qsTr("Testing the 2 extra processor cores")
    })

    function refresh() {
        Backend.call("bc250.status", {}, (r, e) => {
            if (e || !r) return
            root.sensors = r.sensors || {}
            if (r.test) root.take(r.test)
        })
    }
    function take(t) {
        const was = root.running
        root.test = t
        if (was && !t.running && !t.guide && shell && t.summary)
            shell.toast(t.summary, t.passed ? "good" : t.passed === false ? "warn" : "info")
    }
    Component.onCompleted: if (Backend.connected) refresh()
    Connections {
        target: Backend
        function onConnectedChanged() { if (Backend.connected) root.refresh() }
        function onNotification(method, params) {
            if (method === "bc250.testProgress" && params) root.take(params)
            else if (method === "bc250.changed" && params) {
                root.sensors = params.sensors || root.sensors
                if (params.test) root.take(params.test)
            }
        }
    }
    Timer { interval: 2000; repeat: true; running: root.running; onTriggered: root.refresh() }

    onVisibleChanged: {
        if (visible) { forceActiveFocus(); tookFocus = true }
        else { if (tookFocus && shell) shell.focusContent(); tookFocus = false }
    }
    function acknowledge() {
        Backend.call("bc250.guideAck", {}, (r, e) => { if (!e && r && r.test) root.test = r.test })
        // Guided tuning started in first setup restarts before the library is
        // built: that comes now.
        const sh = shell
        Backend.call("system.onboarding", {}, (o, e) => {
            if (!e && o && !o.libraryBuilt && sh) sh.push(Qt.resolvedUrl("LibrarySetupPage.qml"), { shell: sh })
        })
    }
    Keys.onPressed: (event) => {
        if (root.results) {
            if (Buttons.is(event, Buttons.a) || Buttons.is(event, Buttons.b) || event.key === Qt.Key_Return)
                root.acknowledge()
        } else if (Buttons.is(event, Buttons.b) || event.key === Qt.Key_Escape) {
            Backend.call("bc250.cancelTest", {})
        }
        event.accepted = true            // nothing behind it while a test runs
    }

    Backdrop { anchors.fill: parent }
    MouseArea { anchors.fill: parent }   // nor by pointer

    Item {
        id: card
        anchors.centerIn: parent
        width: 1100
        height: column.implicitHeight + 120
        Glass { anchors.fill: parent; solid: true }

        Column {
            id: column
            anchors.centerIn: parent
            width: parent.width - 140
            spacing: 26

            Text {
                visible: !!root.guide && !root.results
                text: visible ? qsTr("Step %1 of %2").arg(Format.number(root.guide.step)).arg(Format.number(root.guide.of)) : ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                text: root.results ? (root.guide.stopped ? qsTr("Guided tuning stopped") : qsTr("Guided tuning finished"))
                      : root.titles[root.test.kind] || qsTr("Testing the hardware")
                color: Theme.text
                font.family: Theme.displayFont
                font.pixelSize: Theme.textHero * 0.7
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
            }
            // The results: one line per part, then A.
            Repeater {
                model: root.results ? root.guide.results : []
                delegate: Text {
                    required property var modelData
                    width: column.width
                    text: (modelData.passed ? "✓  " : "–  ") + modelData.summary
                    color: modelData.passed ? Theme.text : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    wrapMode: Text.WordWrap
                }
            }
            Text {
                width: parent.width
                visible: !root.results
                text: root.test.stage || qsTr("Starting…")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                wrapMode: Text.WordWrap
            }
            // The progress bar: the test's own fraction, eased.
            Rectangle {
                visible: !root.results
                width: parent.width
                height: 14
                radius: height / 2
                color: Theme.fade(Theme.text, 0.12)
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(1, root.test.progress || 0))
                    height: parent.height
                    radius: parent.radius
                    color: Theme.accent
                    Behavior on width { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                }
            }
            Row {
                visible: !root.results
                spacing: 60
                Repeater {
                    model: [
                        { label: qsTr("Processor"), value: root.sensors.cpuTempC },
                        { label: qsTr("Graphics"), value: root.sensors.gpuTempC },
                        { label: qsTr("Fan"), value: root.sensors.fanRpm, speed: true },
                    ]
                    delegate: Column {
                        required property var modelData
                        spacing: 4
                        Text {
                            text: modelData.label
                            color: Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                        }
                        Text {
                            text: modelData.value === undefined || modelData.value === null ? "–"
                                  : modelData.speed ? qsTr("%1 rpm").arg(Format.number(modelData.value))
                                  : Format.temperature(modelData.value)
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textLarge
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }
            Text {
                width: parent.width
                text: root.results ? Theme.panes ? qsTr("The console now always uses what passed. To change it, open Settings, BC-250 hardware.")
                      : qsTr("The console now always uses what passed. To change it, open System › Advanced › BC-250 hardware.")
                      : qsTr("You can't use the console until the test ends. If you stop it, only what has passed is kept.")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
            }
            HintBar {
                seated: true
                anchors.right: parent.right
                hints: root.results ? [{ button: "a", text: qsTr("Continue") }] : [{ button: "b", text: qsTr("Stop the test") }]
            }
        }
    }
}
