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
    readonly property var currentDrive: drives.length > 0 ? drives[Math.min(driveIndex, drives.length - 1)] : null
    readonly property var readyDrives: drives.filter(d => d.ready)
    hints: {
        const h = [{ button: "a", text: "Select" }]
        if (drives.length > 1) h.push({ button: "lt", text: "Prev drive" }, { button: "rt", text: "Next drive" })
        h.push({ button: "b", text: "Back" })
        return h
    }

    loading: !loaded   // P8: placeholders until the daemon first answers
    waitTop: 116       // its list sits under the drive chip and the usage bar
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
    // Space is asked for again when what is on the drive changes, not each time
    // the list is worked out: the answer makes new drives, which work it out again.
    readonly property string holding: driveGames.map(g => g.id + ":" + (g.installSize || 0)).join("|")
    onHoldingChanged: refresh()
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
                  : Format.games(page.driveGames.length)
                    + (page.gamesTotal ? ", " + Format.bytes(page.gamesTotal) : "") },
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
                    Busy.run("uninstall:" + g.id, qsTr("Starting the move…"), "storage.moveGame", { gameId: g.id, targetStorageId: sid },
                             () => page.shell.toast(qsTr("Moving %1…").arg(g.title), "info"))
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
                () => Busy.run("uninstall:" + g.id, qsTr("Uninstalling…"), "library.uninstall", { gameId: g.id },
                               () => page.shell.toast(qsTr("%1 is being uninstalled").arg(g.title), "info"))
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
                text: "Format " + d.name + " for Mudos", busy: Busy.text("format:" + d.devName),
                subtitle: "Erases " + d.device + " and creates a ready-to-play ext4 game drive",
                detail: Format.bytes(d.total || 0),
                action: () => {
                    confirm.ask(
                        "Format " + d.name + "?",
                        "This will erase all data on " + d.device + " (" + Format.bytes(d.total || 0)
                        + ") and prepare it for Mudos games." + page.contentsText(d),
                        "Format Drive",
                        () => {
                            // A big, slow drive takes many minutes; what it did is read again if so.
                            Busy.run("format:" + d.devName, qsTr("Formatting %1…").arg(d.name), "storage.format", { device: d.devName, label: "MUDOS_GAMES", diskseq: d.diskseq || "" }, () => {
                                page.shell.toast(qsTr("%1 is formatted and ready").arg(d.name), "good")
                                page.refresh()
                            }, { limit: 1200000, failed: err => page.shell.notice("Format failed", err),
                                 recheck: finish => { page.refresh(); finish(false) } })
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
                busy: Busy.text("mount:" + d.partName),
                action: () => Busy.run("mount:" + d.partName, qsTr("Mounting %1…").arg(d.name), "storage.mount", { device: d.partName }, () => {
                    page.shell.toast(qsTr("%1 mounted").arg(d.name), "good")
                    page.refresh()
                }, { limit: 90000 })
            })
        }
        if (d.ready && !d.default) {
            items.push({
                text: "Set as default install drive",
                subtitle: "New downloads pre-select " + d.name,
                busy: Busy.text("default-drive"),
                action: () => Busy.run("default-drive", qsTr("Changing…"), "storage.setDefault", { storageId: d.id },
                                       () => page.shell.toast(qsTr("%1 is now the default drive").arg(d.name), "good"))
            })
        }
        if (page.readyDrives.length > 1) {
            items.push({
                text: "Ask where to install games",
                subtitle: page.alwaysAsk ? "Prompt to choose a drive on every install" : "Install straight to the default drive",
                detail: page.alwaysAsk ? "On" : "Off",
                busy: Busy.text("ask-drive"),
                action: () => Busy.run("ask-drive", qsTr("Changing…"), "storage.setAlwaysAsk", { alwaysAsk: !page.alwaysAsk })
            })
        }
        if (d.removable && d.mounted) {
            items.push({
                text: "Safely eject " + d.name, busy: Busy.text("eject:" + d.id),
                subtitle: "Flush writes and unmount before removing the card or drive",
                action: () => confirm.ask(
                    "Safely eject " + d.name + "?",
                    "Games on this drive will stay in your Library marked unplugged until reconnected.",
                    "Eject",
                    () => Busy.run("eject:" + d.id, qsTr("Ejecting %1…").arg(d.name), "storage.eject", { storageId: d.id },
                                   () => page.shell.toast(qsTr("%1 can now be safely removed").arg(d.name), "good"), { limit: 120000 })
                )
            })
        }
        for (const g of page.driveGames) {
            items.push({
                text: g.title,
                subtitle: Format.sourceName(g),
                detail: g.installSize ? Format.bytes(g.installSize) : "", busy: Busy.text("uninstall:" + g.id),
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
        items: page.menuItems
    }

    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
}
