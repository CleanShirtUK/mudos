import QtQuick
import Mudos

// Multi-drive Storage Manager: switch between Internal Storage, microSD cards,
// USB drives, and secondary NVMe/SATA drives (LT / RT). Format new SD/USB
// cards for Mudos in one press, choose default install location, toggle
// "Always ask on install", safely eject removable drives, and move or
// uninstall games per drive.
SubPage {
    id: page
    title: qsTr("Storage")
    property var drives: []
    property string defaultId: "internal"
    property bool alwaysAsk: true
    property int driveIndex: 0
    readonly property var currentDrive: drives.length > 0 ? drives[Math.min(driveIndex, drives.length - 1)] : null
    readonly property var readyDrives: drives.filter(d => d.ready)
    category: "storage"
    hints: {
        const h = [{ button: "a", text: qsTr("Select") }]
        if (drives.length > 1 && !Theme.panes) h.push({ button: "lt", text: qsTr("Previous drive") }, { button: "rt", text: qsTr("Next drive") })
        h.push({ button: "b", text: qsTr("Back") })
        return h
    }

    loading: !loaded   // P8: placeholders until the daemon first answers
    waitTop: Theme.panes ? 0 : 148       // its list sits under the drive's name and how full it is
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
    // The drive an open question is about: gone or another one in its place
    // (both can be called sdb), the question goes too.
    property var asked: null
    function same(a, b) { return !!a && !!b && !!page.formatId(a) && a.devName === b.devName && page.formatId(a) === page.formatId(b) && a.total === b.total }
    // The service's own mark for exactly this drive, sent back as it came;
    // storage.format refuses a drive it doesn't fit.
    function formatId(d) { return d.formatId || "" }
    onDrivesChanged: {
        if (!page.asked || page.drives.some(d => page.same(d, page.asked))) return
        page.asked = null
        if (!confirm.visible) return
        confirm.close()
        page.gone()
    }
    function gone() { page.shell.notice(qsTr("Nothing was erased"), qsTr("That drive was taken out or changed. Choose it again.")) }
    // What tells it from another of the same name and size.
    function whichDrive(d) {
        const serial = String(d.serial || "").trim()
        return !serial ? (d.devName || "") : qsTr("%1, serial number ends in %2").arg(d.devName).arg(serial.slice(-4))
    }
    Component.onCompleted: refresh()
    // At the top for each drive, and once the first answer fills the list.
    onLoadedChanged: Qt.callLater(() => menu.currentIndex = 0)
    onDriveIndexChanged: Qt.callLater(() => { menu.currentIndex = 0; menu.reveal() })

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "storage.changed" && params) {
                page.drives = params.drives || []
                page.defaultId = params.defaultId || "internal"
                page.alwaysAsk = params.alwaysAsk !== undefined ? !!params.alwaysAsk : true
                if (page.driveIndex >= page.drives.length) page.driveIndex = 0
            }
            if (method === "job.changed" && params && params.kind === "move" && params.state === "done")
                page.refresh()
        }
    }

    function turn(by) { page.driveIndex = (page.driveIndex + by + page.drives.length) % page.drives.length }
    Keys.onPressed: (event) => {
        if (!Theme.panes && event.key === Buttons.lt && page.drives.length > 1) {
            page.turn(-1)
            event.accepted = true
        } else if (!Theme.panes && event.key === Buttons.rt && page.drives.length > 1) {
            page.turn(1)
            event.accepted = true
        }
    }

    GameFilter { id: games; installedOnly: true }
    readonly property var driveGames: {
        games.revision; Backend.jobs
        return page.gamesOn(Theme.panes ? null : page.currentDrive)
    }
    // (null: on any of them.)
    function gamesOn(drv) {
        if (drv && !drv.ready) return []
        const list = []
        for (let i = 0; i < games.count; i++) {
            const g = games.get(i)
            const sid = g.storageId || "internal"
            if (!drv || sid === drv.id) list.push(g)
        }
        return list.sort((a, b) => (b.installSize || 0) - (a.installSize || 0))
    }
    // Space is asked for again when what is on the drive changes, not each time
    // the list is worked out: the answer makes new drives, which work it out again.
    readonly property string holding: driveGames.map(g => g.id + ":" + (g.installSize || 0)).join("|")
    onHoldingChanged: refresh()
    readonly property real gamesTotal: driveGames.reduce((n, g) => n + (g.installSize || 0), 0)

    function kindLabel(k) {
        return k === "sdcard" ? qsTr("Memory card")
             : k === "usb" ? qsTr("USB drive")
             : k === "folder" ? qsTr("Folder")
             : k === "drive" ? qsTr("Second drive") : qsTr("Built-in drive")
    }

    function driveFacts(d) {
        return [{ label: qsTr("Type"), value: page.kindLabel(d.kind) }, { label: qsTr("Size"), value: Format.bytes(d.total || 0) }]
            .concat(d.devName ? [{ label: qsTr("Device"), value: page.whichDrive(d) }] : [])
    }
    aside: {
        const d = page.currentDrive
        if (!d) return ({ about: qsTr("No drives found.") })
        if (d.osDisk) {
            // P1-9: another operating system's disk is shown, never formatted.
            return ({ title: qsTr("Not for games"), facts: page.driveFacts(d),
                      about: qsTr("This drive holds %1. Mudos leaves it alone, so nothing on it can be erased from here.").arg(d.osDisk) })
        }
        if (d.needsFormat) {
            return ({ title: qsTr("Not ready for games yet"), facts: page.driveFacts(d),
                      about: qsTr("Mudos has to erase this drive before it can keep games on it. Afterwards it is ready whenever you plug it in, but a Windows PC can't read it.") })
        }
        return menu.selected && menu.selected.panel || ({ title: d.name, facts: page.driveFacts(d) })
    }

    // ---- Which drive (LT / RT): its name in the list's own width, however
    // long; a chip for each ran under the panel and off the screen ------------
    Backing { wanted: !Theme.panes; target: driveBar; padding: 0 }
    Item {
        id: driveBar
        readonly property int inset: Theme.panes ? 24 : Theme.boxed ? Theme.inset : 0
        readonly property var drive: page.currentDrive
        // Only a drive that says how full it is (not one still to be set up).
        readonly property bool measured: !!drive && drive.total > 0 && !!drive.ready
        visible: !!drive && !Theme.panes
        width: page.listWidth
        height: Theme.panes ? 0 : driveCol.height + (Theme.panes ? 0 : 2 * inset)
        Column {
            id: driveCol
            x: driveBar.inset
            width: parent.width - 2 * driveBar.inset
            y: (driveBar.height - height) / 2
            spacing: 16
            Item {
                width: parent.width
                height: Math.max(driveName.height, place.height, page.drives.length > 1 ? 56 : 0)
                Text {
                    id: driveName
                    anchors { left: parent.left; right: place.left; rightMargin: 24; verticalCenter: parent.verticalCenter }
                    text: driveBar.drive ? driveBar.drive.name : ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Row {   // LT / RT, and the same for a finger or a mouse
                    id: place
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                    Text {
                        visible: page.drives.length > 1
                        width: 56; height: 56
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "‹"
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textTitle
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Previous drive")
                        TapHandler { onTapped: page.turn(-1) }
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.drives.length > 1 ? qsTr("Drive %1 of %2").arg(Format.number(page.driveIndex + 1)).arg(Format.number(page.drives.length)) : ""
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                    Text {
                        visible: page.drives.length > 1
                        width: 56; height: 56
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "›"
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textTitle
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Next drive")
                        TapHandler { onTapped: page.turn(1) }
                    }
                }
            }
            Text {
                visible: driveBar.measured
                text: driveBar.measured ? qsTr("%1 free of %2").arg(Format.bytes(driveBar.drive.free)).arg(Format.bytes(driveBar.drive.total)) : ""
                color: Theme.text
                font.family: Theme.labelFont
                font.pixelSize: Theme.textSmall
                font.weight: Theme.labelWeight
            }
            Rectangle {
                visible: driveBar.measured
                width: parent.width
                height: 16
                radius: Theme.corner(8)
                color: Theme.fade(Theme.text, 0.18)
                ProgressStrip {
                    anchors.fill: parent
                    value: driveBar.measured ? driveBar.drive.used / driveBar.drive.total : 0
                }
            }
        }
    }

    function moveJobFor(gameId) {
        return Backend.jobs.find(j => j.gameId === gameId && j.kind === "move"
                                      && (j.state === "running" || j.state === "queued")) || null
    }
    function confirmMoveGame(g, dest) {
        if (!g || !dest) return
        const size = g.installSize || 0
        const srcName = g.storageName || (page.currentDrive ? page.currentDrive.name : qsTr("Internal Storage"))
        const afterFree = dest.free ? Math.max(0, dest.free - size) : 0
        const body = (size > 0
            ? qsTr("Moves %1 from %2 to %3.").arg(Format.bytes(size)).arg(srcName).arg(dest.name)
            : qsTr("Moves this game from %1 to %2.").arg(srcName).arg(dest.name))
            + (size > 0 && dest.free ? " " + qsTr("About %1 will remain free on %2.").arg(Format.bytes(afterFree)).arg(dest.name) : "")
            + " " + qsTr("The original copy is only removed after the copy finishes safely.")
        confirm.ask(qsTr("Move %1 to %2?").arg(g.title).arg(dest.name), body, qsTr("Move"),
                    () => Busy.run("move:" + g.id, qsTr("Starting the move…"), "storage.moveGame",
                                   { gameId: g.id, targetStorageId: dest.id },
                                   () => page.shell.toast(qsTr("Moving %1 to %2…").arg(g.title).arg(dest.name), "info")))
    }
    function openMoveGamesPicker(dest) {
        const movable = page.driveGames.filter(g => g.canMove !== false && !g.driveDisconnected && !g.managedInstall && !page.moveJobFor(g.id))
        if (!movable.length) {
            page.shell.toast(qsTr("No games on this drive can be moved right now"), "info")
            return
        }
        sheet.choose({
            label: qsTr("Move to %1").arg(dest.name),
            note: dest.free ? qsTr("%1 free on %2").arg(Format.bytes(dest.free)).arg(dest.name) : "",
            current: "",
            choices: movable.map(g => {
                const needBytes = (g.installSize || 0) + 128 * 1024 * 1024
                const fits = !dest.free || dest.free >= needBytes
                return {
                    value: g.id,
                    text: g.title,
                    enabled: fits,
                    subtitle: fits ? Format.madeFor(g) : qsTr("Not enough space (%1 free)").arg(Format.bytes(dest.free || 0)),
                    detail: g.installSize ? Format.bytes(g.installSize) : ""
                }
            }),
            pick: (gid) => {
                const game = movable.find(x => x.id === gid)
                if (game) page.confirmMoveGame(game, dest)
            }
        })
    }
    // What can be done with a game, beside it in the list.
    function gamePanel(g, moving) {
        if (moving) return { title: g.title, options: [{ text: qsTr("Stop moving it"), action: () => page.shell.cancelDownload(confirm, moving) }] }
        const others = page.readyDrives.filter(d => d.id !== (g.storageId || "internal"))
        const canMove = g.canMove !== false && !g.driveDisconnected && !g.managedInstall
        const needBytes = (g.installSize || 0) + 128 * 1024 * 1024
        return {
            title: g.title,
            options: (canMove ? others : []).map(d => {
                const fits = !d.free || d.free >= needBytes
                return { text: qsTr("Move to %1").arg(d.name), enabled: fits, action: () => page.confirmMoveGame(g, d),
                         detail: fits ? qsTr("%1 free").arg(Format.bytes(d.free || 0)) : qsTr("Not enough space (%1 free)").arg(Format.bytes(d.free || 0)) }
            }).concat([g.managedInstall
                ? { text: qsTr("Manage in Accounts"), action: () => page.shell.openSettings("accounts") }
                : { text: qsTr("Uninstall"), action: () => confirm.ask(
                        qsTr("Uninstall %1?").arg(g.title),
                        (g.installSize ? qsTr("Frees %1.").arg(Format.bytes(g.installSize)) + " " : "")
                        + qsTr("Your saves stay, and you can install it again."),
                        qsTr("Uninstall"),
                        () => Busy.run("uninstall:" + g.id, qsTr("Uninstalling…"), "library.uninstall", { gameId: g.id },
                                       () => page.shell.toast(qsTr("%1 is being uninstalled").arg(g.title), "info"))) }]),
            note: others.length && !canMove && g.moveReason ? g.moveReason : ""
        }
    }

    // What games no longer installed left behind, on every drive: looked for
    // when asked, listed, and deleted only once the player says so.
    function lookForLeftovers() {
        Busy.run("leftovers", qsTr("Looking for leftover files…"), "storage.leftovers", {}, found => {
            const items = found.items || []
            const stays = found.kept > 0 ? qsTr("Some games you uninstalled still have saves only on this console. Those stay.") : ""
            if (!items.length) {
                page.shell.notice(qsTr("Nothing to clean up"), stays || qsTr("Mudos found no files left behind by games you no longer have."))
                return
            }
            const most = items.slice(0, 5).map(i => qsTr("%1 (%2)").arg(page.leftoverName(i)).arg(Format.bytes(i.size)))
            if (items.length > most.length) most.push(qsTr("%1 more").arg(Format.number(items.length - most.length)))
            confirm.ask(qsTr("Free up %1?").arg(Format.bytes(found.size)),
                        qsTr("Deletes files left behind by games that are not installed. Your installed games and downloads stay as they are.")
                        + (stays ? " " + stays : "") + "\n\n" + most.join("; "),
                        qsTr("Clean up"),
                        () => Busy.run("leftovers", qsTr("Cleaning up…"), "storage.cleanLeftovers", { ids: items.map(i => i.id) }, r => {
                            page.shell.toast(r.left > 0 ? qsTr("%1 freed. Some files are in use and stay for now.").arg(Format.bytes(r.freed))
                                                        : qsTr("%1 freed").arg(Format.bytes(r.freed)), r.left > 0 ? "info" : "good")
                            page.refresh()
                        }, { limit: 1200000 }))
        }, { limit: 180000 })
    }
    function leftoverName(i) {
        return i.kind === "prefix" ? qsTr("Windows files of %1").arg(i.name)
             : i.kind === "lock" ? qsTr("Xbox download lock") : i.name
    }

    // What a format erases, listed in its confirmation (P1-9).
    function contentsText(d) {
        const parts = (d.contents || []).map(p => {
            const what = [p.label, p.fstype || p.kind || qsTr("no file system")].filter(x => !!x).join(", ")
            return qsTr("%1 (%2)").arg(what).arg(Format.bytes(p.size || 0))
        })
        return parts.length ? "\n\n" + qsTr("On it now: %1").arg(parts.join("; ")) : ""
    }

    readonly property var menuItems: Theme.panes ? flatRows : rowsFor(page.currentDrive)
    // Hard-edged: what goes for every drive, one still to be set up, then the
    // drives with games on them side by side, over the games on the chosen one.
    readonly property var shelves: page.drives.filter(d => d.ready && page.gamesOn(d).length > 0)
    property string shelfId: ""
    readonly property int shelf: Math.max(0, shelves.findIndex(d => d.id === shelfId))
    function driveRow(d) {
        return { key: "drive:" + (d.id || d.devName), text: d.name,
            value: d.osDisk ? qsTr("Not for games") : d.needsFormat ? qsTr("Not ready for games yet")
                 : d.ready && d.total ? qsTr("%1 free of %2").arg(Format.bytes(d.free)).arg(Format.bytes(d.total)) : qsTr("Not connected"),
            busy: page.driveBusy(d), panel: { facts: (d.osDisk ? [{ label: qsTr("This drive holds %1. Mudos leaves it alone, so nothing on it can be erased from here.").arg(d.osDisk) }]
                : d.needsFormat ? [{ label: qsTr("Mudos has to erase this drive before it can keep games on it. Afterwards it is ready whenever you plug it in, but a Windows PC can't read it.") }] : []).concat(page.driveFacts(d)) },
            rows: page.driveActions(d) }
    }
    function driveActions(d) { return d.osDisk ? [] : page.rowsFor(d).filter(r => r.kind === "drive").map(r => Object.assign({ closes: true, quiet: true }, r)) }
    function driveBusy(d) { return ["format:" + d.devName, "mount:" + d.partName, "eject:" + d.id].map(k => Busy.text(k)).find(x => x) || "" }
    readonly property var flatRows: {
        const shared = page.drives.length ? page.rowsFor(page.drives.find(d => d.id === "internal") || page.drives[0]) : []
        const rows = [Object.assign({ key: "ask", quiet: true }, page.askRow)]
        rows.push(...shared.filter(r => r.kind === "clean").map(r => Object.assign({ key: "clean", quiet: true }, r)))
        rows.push(...page.drives.filter(d => !page.shelves.includes(d)).map(d => page.driveRow(d)))
        if (!page.shelves.length) return rows
        const here = page.shelves[page.shelf]
        rows.push({ key: "drives", at: page.shelf, move: to => page.shelfId = page.shelves[to].id, hint: page.driveActions(here).length ? qsTr("Options") : null,
            cells: page.shelves.map(d => ({ text: d.name, value: page.driveBusy(d) || qsTr("%1 free of %2").arg(Format.bytes(d.free || 0)).arg(Format.bytes(d.total || 0)) })),
            rows: page.driveActions(here) })
        rows.push(...page.gamesOn(here).map(g => page.shelfGame(g)))
        return rows
    }
    function shelfGame(g) {
        const row = page.gameRow(g), mv = page.moveJobFor(g.id)
        if (mv) return Object.assign(row, { quiet: true, panel: null, rows: [{ text: qsTr("Stop moving it"), action: () => page.shell.cancelDownload(confirm, mv) }] })
        const need = (g.installSize || 0) + 128 * 1024 * 1024
        const others = page.readyDrives.filter(d => d.id !== (g.storageId || "internal"))
        const rest = (page.gamePanel(g, null).options || [])
        return Object.assign(row, { quiet: true, panel: null, rows: [
            { key: "open", text: qsTr("Open"), action: () => page.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: page.shell, gameId: g.id }) },
            !others.length ? null : !page.movable(g) ? { key: "move", text: qsTr("Move"), enabled: false, value: g.moveReason || qsTr("Can't be moved") }
                : { key: "move", text: qsTr("Move"), rows: others.map(d => {
                    const fits = !d.free || d.free >= need
                    return { key: d.id, text: d.name, enabled: fits, hint: qsTr("Move here"), action: () => page.confirmMoveGame(g, d),
                             value: fits ? qsTr("%1 free").arg(Format.bytes(d.free || 0)) : qsTr("Not enough space (%1 free)").arg(Format.bytes(d.free || 0)) }
                }) },
            rest[rest.length - 1],        // (uninstall, or where it is looked after)
        ].filter(r => r) })
    }
    function movable(g) { return g.canMove !== false && !g.driveDisconnected && !g.managedInstall && !page.moveJobFor(g.id) }
    function gameRow(g) {
        const mv = page.moveJobFor(g.id)
        return { key: "game:" + g.id, text: g.title,
                 detail: mv ? qsTr("Moving…") + (mv.progress >= 0 ? " " + qsTr("%1%").arg(Format.number(mv.progress * 100)) : "")
                            : g.installSize ? Format.bytes(g.installSize) : "",
                 busy: Busy.text("move:" + g.id) || Busy.text("uninstall:" + g.id), panel: page.gamePanel(g, mv) }
    }
    readonly property var askRow: ({
        kind: "ask", text: qsTr("Ask for a drive at every install"),
        busy: Busy.text("ask-drive"),
        panel: Object.assign({ title: qsTr("Ask for a drive at every install"), about: qsTr("When this is off, new games go to the drive you chose for them.") },
                             Ui.onOff(page.alwaysAsk, on => Busy.run("ask-drive", qsTr("Changing…"), "storage.setAlwaysAsk", { alwaysAsk: on }, () => page.refresh())))
    })
    function rowsFor(d) {
        if (!d) return []
        const items = []
        if (d.needsFormat) {
            items.push({
                kind: "drive", text: qsTr("Erase and use for games"), danger: true, busy: Busy.text("format:" + d.devName),
                // Without the service's mark a swapped drive could not be told from this one.
                enabled: !!page.formatId(d),
                subtitle: page.formatId(d) ? "" : qsTr("Mudos can't tell which drive this is. Take it out and put it back in."),
                action: () => {
                    const fmtId = page.formatId(d)
                    Backend.call("storage.prepareFormat", { device: d.devName, id: fmtId, total: d.total }, (prep, prepErr) => {
                        if (prepErr || !prep || !prep.confirmToken) {
                            page.shell.notice(qsTr("The drive could not be prepared"), String(prepErr || qsTr("Confirmation failed.")))
                            return
                        }
                        page.asked = d
                        confirm.ask(
                            qsTr("Erase %1?").arg(d.name),
                            qsTr("Everything on this drive (%1, %2) is erased and cannot be brought back.").arg(Format.bytes(d.total || 0)).arg(page.whichDrive(d))
                            + page.contentsText(d),
                            qsTr("Erase the drive"),
                            () => {
                                page.asked = null
                                if (!page.drives.some(x => page.same(x, d))) { page.gone(); return }
                                // A big, slow drive takes many minutes; what it did is read again if so.
                                Busy.run("format:" + d.devName, qsTr("Erasing %1…").arg(d.name), "storage.format", { device: d.devName, id: page.formatId(d), total: d.total, label: "MUDOS_GAMES", confirmToken: prep.confirmToken }, () => {
                                    page.shell.toast(qsTr("%1 is ready for games").arg(d.name), "good")
                                    page.refresh()
                                }, { limit: 1200000, failed: err => page.shell.notice(qsTr("The drive could not be prepared"), err),
                                     recheck: finish => { page.refresh(); finish(false) } })
                            }
                        )
                    })
                }
            })
            return items
        }
        if (d.needsMount && d.partName) {
            items.push({
                kind: "drive", text: qsTr("Use this drive"), panel: { title: qsTr("Use this drive"), facts: page.driveFacts(d) },
                busy: Busy.text("mount:" + d.partName),
                action: () => Busy.run("mount:" + d.partName, qsTr("Opening %1…").arg(d.name), "storage.mount", { device: d.partName, id: d.id }, () => {
                    page.shell.toast(qsTr("%1 is ready").arg(d.name), "good")
                    page.refresh()
                }, { limit: 90000 })
            })
        }
        if (d.ready && !d.default) {
            items.push({
                kind: "drive", text: qsTr("Put new games here"), panel: { title: qsTr("Put new games here"), facts: page.driveFacts(d) },
                busy: Busy.text("default-drive"),
                action: () => Busy.run("default-drive", qsTr("Changing…"), "storage.setDefault", { storageId: d.id },
                                       () => page.shell.toast(qsTr("New games now go to %1").arg(d.name), "good"))
            })
        }
        if (page.readyDrives.length > 1) {
            items.push(page.askRow)
        }
        if (d.removable && d.mounted) {
            items.push({
                kind: "drive", text: d.kind === "sdcard" ? qsTr("Take out this memory card") : qsTr("Unplug this drive"), busy: Busy.text("eject:" + d.id),
                panel: { title: d.name, facts: page.driveFacts(d) },
                action: () => confirm.ask(
                    qsTr("Take out %1?").arg(d.name),
                    qsTr("Its games can't be played until you plug it in again. Wait for the message before you take it out."),
                    qsTr("Continue"),
                    () => Busy.run("eject:" + d.id, qsTr("Finishing with %1…").arg(d.name), "storage.eject", { storageId: d.id },
                                   () => page.shell.toast(qsTr("You can take out %1 now").arg(d.name), "good"), { limit: 120000 })
                )
            })
        }
        const movableCount = page.driveGames.filter(g => g.canMove !== false && !g.driveDisconnected && !g.managedInstall && !page.moveJobFor(g.id)).length
        if (d.ready && page.readyDrives.length > 1 && movableCount > 0) {
            items.push({
                text: qsTr("Move games to another drive"),
                panel: { title: qsTr("Move games to another drive"),
                         options: page.readyDrives.filter(x => x.id !== d.id).map(x => ({
                             text: x.name, detail: qsTr("%1 free").arg(Format.bytes(x.free || 0)), action: () => page.openMoveGamesPicker(x) })) }
            })
        }
        if (d.id === "internal") {
            items.push({
                kind: "clean", text: qsTr("Clean up leftover files"),
                busy: Busy.text("leftovers"),
                panel: { title: qsTr("Clean up leftover files"), about: qsTr("Removes files from games you no longer have. Keeps any save with no other copy.") },
                action: () => page.lookForLeftovers()
            })
        }
        if (page.driveGames.length) items.push({ heading: qsTr("Games on this drive") })
        for (const g of page.driveGames) items.push(page.gameRow(g))
        return items
    }

    MenuList {
        id: menu
        anchors { left: parent.left; top: driveBar.bottom; topMargin: Theme.panes ? 0 : 24; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: page.menuItems
        backed: page.menuItems.length > 0
    }

    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu; onVisibleChanged: if (!visible) Qt.callLater(() => { if (!confirm.visible) page.asked = null }) }
    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
}
