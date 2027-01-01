import QtQuick
import Mudos

// The console itself: its software and name on the left, its hardware beside.
SubPage {
    id: page
    title: qsTr("About this console")
    category: "about"
    property var info: ({})
    loading: !loaded
    onRetry: refresh
    function refresh() {
        Backend.call("system.info", {}, (r, e) => {
            if (page.answered(e || (r ? "" : qsTr("no answer")))) page.info = r
        })
    }
    Component.onCompleted: refresh()

    function uptime(seconds) {
        if (!seconds) return "—"
        const d = Math.floor(seconds / 86400), h = Math.floor(seconds % 86400 / 3600), m = Math.floor(seconds % 3600 / 60)
        return d === 1 ? qsTr("1 day %1 h").arg(Format.number(h))
             : d ? qsTr("%1 days %2 h").arg(Format.number(d)).arg(Format.number(h))
             : h ? qsTr("%1 h %2 min").arg(Format.number(h)).arg(Format.number(m)) : qsTr("%1 min").arg(Format.number(m))
    }

    readonly property var facts: [
        { label: qsTr("Version"), value: Format.release(page.info.version) || qsTr("Not a release") },
    ].concat(Backend.connected ? [] : [{ label: qsTr("Mudos service"), value: qsTr("Not running"), tone: "bad" }], [
        { label: Theme.panes ? qsTr("Network name") : qsTr("Name on the network"), value: page.info.hostname || "" },
        { label: qsTr("Address"), value: page.info.address || qsTr("Not connected") },
        { label: qsTr("Controllers"), value: qsTr("%1 connected").arg(Format.number(Gamepad.controllers.length)) },
        { label: qsTr("On for"), value: page.uptime(page.info.uptime) },
    ])
    // Hard-edged: Settings, About and reset.
    ResetRows { id: resets; shell: page.shell; host: page; returnFocus: list }
    hints: Theme.panes ? [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }] : [{ button: "b", text: qsTr("Back") }]
    MenuList {
        id: list
        visible: Theme.panes
        focus: Theme.panes
        anchors.fill: parent
        items: !Theme.panes ? [] : resets.items.concat([{ heading: qsTr("About this console"),
            facts: page.facts.filter(f => f.label !== qsTr("Controllers")).concat(page.hardware.facts).filter(f => f.value) }])
    }
    asideMinHeight: factsPanel.implicitHeight
    aside: page.hardware
    readonly property var hardware: ({
        title: qsTr("Hardware"),
        facts: [
            { label: qsTr("Processor"), value: page.info.cpu || "" },
            { label: qsTr("Graphics"), value: page.info.gpu || "" },
            { label: qsTr("Memory"), value: page.info.memory ? Format.bytes(page.info.memory) : "" },
            { label: qsTr("System"), value: page.info.os || "" },
            { label: qsTr("Kernel"), value: page.info.kernel || "" },
            { label: qsTr("Xbox games"), value: qsTr("With Xodus") },
        ] })

    DetailPanel {
        id: factsPanel
        visible: !Theme.panes
        width: page.listWidth - x
        height: implicitHeight
        detail: ({ title: qsTr("Console"), facts: page.facts })
    }
}
