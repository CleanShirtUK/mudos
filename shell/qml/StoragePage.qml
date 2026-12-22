import QtQuick
import Mudos

// Multi-drive Storage Manager: switch between Internal Storage, microSD cards,
// USB drives, and secondary NVMe/SATA drives (LT / RT). Format new SD/USB
// cards for Mudos in one press, choose default install location, toggle
// "Always ask on install", safely eject removable drives, and move or
// uninstall games per drive.
SubPage {
    id: page
    title: "Storage"
    property var drives: []
    property string defaultId: "internal"
    property bool alwaysAsk: true
    property int driveIndex: 0
    property bool busy: false
    readonly property var currentDrive: drives.length > 0 ? drives[Math.min(driveIndex, drives.length - 1)] : null
    readonly property var readyDrives: drives.filter(d => d.ready)
    hints: {
        const h = [{ button: "a", text: "Select" }]
        if (drives.length > 1) h.push({ button: "lt", text: "Prev drive" }, { button: "rt", text: "Next drive" })
        h.push({ button: "b", text: "Back" })
        return h
    }

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() {
        Backend.call("storage.list", {}, (r, e) => {
            if (!page.answered(e || (r ? "" : qsTr("no answer")))) return
            page.drives = r.drives || []
            page.defaultId = r.defaultId || "internal"
            page.alwaysAsk = r.alwaysAsk !== undefined ? !!r.alwaysAsk : true
            if (page.driveIndex >= page.drives.length) page.driveIndex = 0
        })
    }
    Component.onCompleted: refresh()

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "storage.changed" && params) {
                page.drives = params.drives || []
                page.defaultId = params.defaultId || "internal"
                page.alwaysAsk = params.alwaysAsk !== undefined ? !!params.alwaysAsk : true
                if (page.driveIndex >= page.drives.length) page.driveIndex = 0
            }
        }
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lt && page.drives.length > 1) {
            page.driveIndex = (page.driveIndex - 1 + page.drives.length) % page.drives.length
            event.accepted = true
        } else if (event.key === Buttons.rt && page.drives.length > 1) {
            page.driveIndex = (page.driveIndex + 1) % page.drives.length
            event.accepted = true
        }
    }

    GameFilter { id: games; installedOnly: true }
    readonly property var driveGames: {
        games.revision; Backend.jobs
        const drv = page.currentDrive
        if (!drv || !drv.ready) return []
        const list = []
        for (let i = 0; i < games.count; i++) {
            const g = games.get(i)
            const sid = g.storageId || "internal"
            if (sid === drv.id) list.push(g)
        }
        return list.sort((a, b) => (b.installSize || 0) - (a.installSize || 0))
    }
    onDriveGamesChanged: refresh()
    readonly property real gamesTotal: driveGames.reduce((n, g) => n + (g.installSize || 0), 0)

    function kindLabel(k) {
        return k === "sdcard" ? "microSD Card"
             : k === "usb" ? "USB Storage"
             : k === "folder" ? "Custom Folder"
             : k === "drive" ? "Secondary Drive" : "Internal Drive"
    }

    asideMinHeight: 560
    aside: {
        const d = page.currentDrive
        if (!d) return ({ about: qsTr("Checking drives…"), facts: [] })
        if (d.osDisk) {
            // P1-9: another operating system's disk is shown, never formatted.
            return ({
                title: qsTr("Drive details"),
                facts: [
                    { label: qsTr("Type"), value: page.kindLabel(d.kind) },
                    { label: qsTr("Device"), value: d.device || "" },
                    { label: qsTr("Holds"), value: d.osDisk, tone: "warn" },
                    { label: qsTr("Capacity"), value: Format.bytes(d.total || 0) },
                ],
                note: qsTr("This drive holds %1. Mudos won't format it, so nothing on it can be erased from here.").arg(d.osDisk)
            })
        }
        if (d.needsFormat) {
            return ({
                title: qsTr("Drive details"),
                facts: [
                    { label: "Type", value: page.kindLabel(d.kind) },
                    { label: "Device", value: d.device || "" },
                    { label: "Current format", value: d.fstype || "Unformatted", tone: "warn" },
                    { label: "Capacity", value: Format.bytes(d.total || 0) },
                ],
                note: "Formatting creates a fast Linux ext4 game drive (with case-folding for Proton) and auto-mounts it whenever inserted."
            })
        }
        const facts = [
            { label: "Type", value: page.kindLabel(d.kind) },
            { label: "Status", value: d.default ? "Default install drive" : (d.ready ? "Ready" : "Not mounted"),
              tone: d.default ? "good" : (d.ready ? "good" : "warn") },
            { label: "Installed games", value: !page.driveGames.length ? "None yet"
                  : qsTr("%n game(s)", "", page.driveGames.length)
                    + (page.gamesTotal ? " · " + Format.bytes(page.gamesTotal) : "") },
        ]
        if (d.fstype) facts.push({ label: "Filesystem", value: d.fstype })
        return ({
            title: qsTr("Drive details"),
            about: d.total ? qsTr("%1 free of %2").arg(Format.bytes(d.free)).arg(Format.bytes(d.total)) : "",
            facts: facts,
            note: page.readyDrives.length > 1
                ? "Uninstalling keeps your saves. You can move games between drives at any time or eject removable cards safely."
                : "Uninstalling keeps your saves. Insert a microSD card or USB drive to expand storage."
        })
    }

    // ---- Drive switcher chips (LT / RT) ------------------------------------
    Row {
        id: driveBar
        anchors { left: parent.left; top: parent.top }
        spacing: 12
        height: 52
        ButtonHint { button: "lt"; visible: page.drives.length > 1; anchors.verticalCenter: parent.verticalCenter }
        Repeater {
            model: page.drives
            Rectangle {
                required property var modelData
                required property int index
                readonly property bool on: index === page.driveIndex
                height: 48
                width: chipLbl.implicitWidth + 36
                radius: Theme.pill(height)
                color: on ? Theme.accent : Theme.surface
                border.width: on ? 0 : 1
                border.color: modelData.needsFormat ? Theme.warn : Theme.line
                Text {
                    id: chipLbl
                    anchors.centerIn: parent
                    text: modelData.name + (modelData.default ? " ★" : modelData.needsFormat ? " (Format)" : "")
                    color: on ? Theme.selectedText : Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.DemiBold
                }
                TapHandler { onTapped: page.driveIndex = index }
            }
        }
        ButtonHint { button: "rt"; visible: page.drives.length > 1; anchors.verticalCenter: parent.verticalCenter }
    }

    // Used space bar for the active drive
    Rectangle {
        id: bar
        anchors { left: parent.left; top: driveBar.bottom; topMargin: 20 }
        width: page.listWidth
        height: 16
        radius: 8
        color: Theme.surface
        ProgressStrip {
            anchors.fill: parent
            value: page.currentDrive && page.currentDrive.total > 0
                   ? page.currentDrive.used / page.currentDrive.total : 0
        }
    }

    function openGameActions(g) {
        const others = page.readyDrives.filter(d => d.id !== (g.storageId || "internal"))
        const rows = []
        if (others.length > 0 && !!g.installPath && !g.driveDisconnected && !g.managedInstall) {
            rows.push({
                label: "Move to another drive",
                value: others.length === 1 ? others[0].name : others.length + " drives",
                current: "",
                choices: others.map(d => ({
                    value: d.id,
                    text: d.name,
                    detail: Format.bytes(d.free) + " free",
                })),
                pick: (sid) => {
                    Backend.call("storage.moveGame", { gameId: g.id, targetStorageId: sid }, (r, err) => {
                        page.shell.toast(err ? err : "Moving " + g.title + "…", err ? "bad" : "info")
                    })
                }
            })
        }
        if (g.managedInstall) {
            rows.push({ label: qsTr("Manage in Accounts"),
                        action: () => page.shell.push(Qt.resolvedUrl("AccountsPage.qml"), { shell: page.shell }) })
        } else rows.push({
            label: "Uninstall " + g.title,
            action: () => confirm.ask(
                "Uninstall " + g.title + "?",
                "Frees " + (g.installSize ? Format.bytes(g.installSize) : "its space")
                + ". Your saves stay, and you can install it again from Available.",
                "Uninstall",
                () => Backend.call("library.uninstall", { gameId: g.id }, (r, err) => {
                    page.shell.toast(err ? err : g.title + " is being uninstalled", err ? "bad" : "info")
                })
            )
        })
        sheet.title = g.title
        sheet.rows = rows
        sheet.show()
    }

    // What a format erases, listed in its confirmation (P1-9).
    function contentsText(d) {
        const parts = (d.contents || []).map(p => {
            const what = [p.label, p.fstype || p.kind || qsTr("no file system")].filter(x => !!x).join(", ")
            return qsTr("%1 (%2)").arg(what).arg(Format.bytes(p.size || 0))
        })
        return parts.length ? "\n\n" + qsTr("On it now: %1").arg(parts.join("; ")) : ""
    }

    readonly property var menuItems: {
        const d = page.currentDrive
        if (!d) return []
        const items = []
        if (d.needsFormat) {
            items.push({
                text: page.busy ? "Formatting drive…" : "Format " + d.name + " for Mudos",
                subtitle: "Erases " + d.device + " and creates a ready-to-play ext4 game drive",
                detail: Format.bytes(d.total || 0),
                action: () => {
                    if (page.busy) return
                    confirm.ask(
                        "Format " + d.name + "?",
                        "This will erase all data on " + d.device + " (" + Format.bytes(d.total || 0)
                        + ") and prepare it for Mudos games." + page.contentsText(d),
                        "Format Drive",
                        () => {
                            page.busy = true
                            page.shell.toast("Formatting " + d.name + "…", "info")
                            Backend.call("storage.format", { device: d.devName, label: "MUDOS_GAMES" }, (r, err) => {
                                page.busy = false
                                if (err) page.shell.notice("Format failed", err)
                                else {
                                    page.shell.toast(d.name + " is formatted and ready!", "good")
                                    page.refresh()
                                }
                            })
                        }
                    )
                }
            })
            return items
        }
        if (d.needsMount && d.partName) {
            items.push({
                text: "Mount " + d.name,
                subtitle: "Make this drive ready for Mudos games",
                action: () => Backend.call("storage.mount", { device: d.partName }, (r, err) => {
                    page.shell.toast(err ? err : d.name + " mounted", err ? "bad" : "good")
                    page.refresh()
                })
            })
        }
        if (d.ready && !d.default) {
            items.push({
                text: "Set as default install drive",
                subtitle: "New downloads pre-select " + d.name,
                action: () => Backend.call("storage.setDefault", { storageId: d.id }, (r, err) => {
                    page.shell.toast(err ? err : d.name + " is now the default drive", err ? "bad" : "good")
                })
            })
        }
        if (page.readyDrives.length > 1) {
            items.push({
                text: "Ask where to install games",
                subtitle: page.alwaysAsk ? "Prompt to choose a drive on every install" : "Install straight to the default drive",
                detail: page.alwaysAsk ? "On" : "Off",
                action: () => Backend.call("storage.setAlwaysAsk", { alwaysAsk: !page.alwaysAsk }, (r, err) => {
                    if (err) page.shell.toast(err, "bad")
                })
            })
        }
        if (d.removable && d.mounted) {
            items.push({
                text: "Safely eject " + d.name,
                subtitle: "Flush writes and unmount before removing the card or drive",
                action: () => confirm.ask(
                    "Safely eject " + d.name + "?",
                    "Games on this drive will stay in your Library marked unplugged until reconnected.",
                    "Eject",
                    () => Backend.call("storage.eject", { storageId: d.id }, (r, err) => {
                        page.shell.toast(err ? err : d.name + " can now be safely removed", err ? "bad" : "good")
                    })
                )
            })
        }
        for (const g of page.driveGames) {
            items.push({
                text: g.title,
                subtitle: Format.sourceName(g),
                detail: g.installSize ? Format.bytes(g.installSize) : "",
                action: () => page.openGameActions(g)
            })
        }
        return items
    }

    MenuList {
        id: menu
        anchors { left: parent.left; top: bar.bottom; topMargin: 28; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        rowHeight: 88
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - rowHeight
        items: page.menuItems
    }

    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
}
