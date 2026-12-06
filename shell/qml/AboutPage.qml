import QtQuick
import Mudos

// The console itself: its software and name on the left, its hardware beside.
SubPage {
    id: page
    title: "About this console"
    property var info: ({})
    Component.onCompleted: Backend.call("system.info", {}, (r, e) => { if (!e) page.info = r })

    function uptime(seconds) {
        if (!seconds) return ""
        const d = Math.floor(seconds / 86400), h = Math.floor(seconds % 86400 / 3600), m = Math.floor(seconds % 3600 / 60)
        return d ? d + (d === 1 ? " day " : " days ") + h + " h" : h ? h + " h " + m + " min" : m + " min"
    }

    readonly property var facts: [
        { label: "Software", value: "Mudos " + Qt.application.version },
        { label: "Console service", value: Backend.connected ? "Running" : "Not running", tone: Backend.connected ? "good" : "bad" },
        { label: "Name on the network", value: page.info.hostname || "" },
        { label: "Address", value: page.info.address || "Not connected", tone: page.info.address ? "" : "warn" },
        { label: "Controllers", value: Gamepad.controllers.length + " connected" },
        { label: "Running for", value: page.uptime(page.info.uptime) },
    ]
    asideMinHeight: factsPanel.implicitHeight
    aside: ({
        title: "Hardware",
        facts: [
            { label: "Processor", value: page.info.cpu || "" },
            { label: "Graphics", value: page.info.gpu || "" },
            { label: "Memory", value: page.info.memory ? Format.bytes(page.info.memory) : "" },
            { label: "System", value: page.info.os || "" },
            { label: "Kernel", value: page.info.kernel || "" },
        ] })

    DetailPanel {
        id: factsPanel
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        height: implicitHeight
        detail: ({ title: "Console", facts: page.facts })
    }
}
