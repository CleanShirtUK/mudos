import QtQuick
import QtQuick.Effects
import Mudos

SubPage {
    id: page
    title: qsTr("Downloads")
    zone: "owned"
    detail: Backend.jobs.length ? Format.games(Backend.jobs.length) : ""
    // Only what applies: Pause and Cancel for a job still going, its order
    // (Menu), Clear for finished ones.
    hints: {
        const jobs = Backend.jobs, job = list.rows[list.currentIndex], h = []
        if (confirm.visible || sheet.visible) return []
        if (job && page.pausable(job))
            h.push({ button: "a", text: job.state === "paused" ? qsTr("Resume")
                                       : job.state === "running" && job.resumable === false ? qsTr("Pause (starts over)") : qsTr("Pause") })
        else if (job && page.retryable(job)) h.push({ button: "a", text: qsTr("Try again") })
        if (job && page.live(job)) h.push({ button: "x", text: qsTr("Cancel") })
        if (job && page.orderChoices(job).length) h.push({ button: "start", text: qsTr("Order") })
        if (jobs.some(j => !page.live(j))) h.push({ button: "y", text: qsTr("Clear finished") })
        h.push({ button: "b", text: qsTr("Back") })
        return h
    }

    function live(job) { return job.state === "queued" || job.state === "running" || job.state === "paused" }
    // Installs pause (what arrived is kept); removals and updates don't.
    function pausable(job) { return job.kind === "install" && live(job) }
    function orderChoices(job) {
        const c = []
        const running = Backend.jobs.find(j => j.state === "running" && j.id !== job.id
                                                 && j.gameId.split(":")[0] === job.gameId.split(":")[0])
        if (job.state !== "running" && job.kind === "install")
            c.push({ label: qsTr("Download now"),
                     // Short: it shares the row with the label.
                     value: !running ? "" : running.resumable === false ? qsTr("After the current one")
                                                                        : qsTr("Pauses the current one"),
                     action: () => page.order("jobs.prioritise", { jobId: job.id },
                                              running && running.resumable === false ? qsTr("%1 is next").arg(job.title)
                                                                                     : qsTr("%1 is downloading now").arg(job.title)) })
        if (job.state === "queued" || job.state === "paused") {
            c.push({ label: qsTr("Move to front"), action: () => page.order("jobs.move", { jobId: job.id, to: "front" }) })
            c.push({ label: qsTr("Move to back"), action: () => page.order("jobs.move", { jobId: job.id, to: "back" }) })
        }
        return c
    }
    function order(method, params, said) {
        Busy.run("job:" + params.jobId, qsTr("Moving it…"), method, params, () => { if (said) page.shell.toast(said, "info") })
    }

    // A failed or cancelled install can be tried again from here, unless
    // another install of the game is already queued.
    function retryable(job) {
        return job.kind === "install" && (job.state === "failed" || job.state === "cancelled")
               && !Backend.jobs.some(j => j.gameId === job.gameId && page.live(j))
    }

    readonly property int inset: Theme.boxed ? 16 : 0   // the lens clear of the panel's edge
    Backing { wanted: !Theme.panes; target: list; padding: page.inset; targetHeight: Math.min(list.height, list.contentHeight) }
    ListView {
        id: list
        anchors { fill: parent; margins: page.inset }
        focus: true
        clip: true
        layer.enabled: (!Theme.panes || Theme.bladed) && ((list.contentY - list.originY > 2) || (list.contentHeight + list.originY - list.contentY > list.height + 2))
        layer.effect: MultiEffect {
            maskEnabled: true
            maskSource: listFade
            maskThresholdMin: 0.5
            maskSpreadAtMin: 1.0
        }
        // Liquid: rows on one panel, the chosen one under a lens that flows (RowLens).
        readonly property bool flowing: Theme.gel.material === "liquid"
        highlightFollowsCurrentItem: !flowing
        highlight: flowing ? rowLens : null
        Component { id: rowLens; RowLens { view: list } }
        // The lens does not scroll the list: this keeps the chosen row in view.
        preferredHighlightBegin: height * 0.28
        preferredHighlightEnd: height * 0.72
        highlightRangeMode: ListView.ApplyRange
        highlightMoveDuration: Theme.fast
        // What is downloading, then what waits in the order it will go
        // (paused ones in their place), then what finished, newest first.
        readonly property var rows: {
            const jobs = Backend.jobs
            return jobs.filter(j => j.state === "running")
                .concat(jobs.filter(j => j.state === "queued" || j.state === "paused"))
                .concat(jobs.filter(j => !page.live(j)).reverse())
        }
        // Progress arrives several times a second. The model is only the row
        // count and each row reads its job from `rows`, so an update refreshes
        // the rows in place instead of resetting the list (which scrolled it
        // and moved the selection: the page jumped). The selection follows its
        // job when the order changes (a queued download starting).
        property var selectedId: null   // a number
        onCurrentIndexChanged: if (rows[currentIndex]) selectedId = rows[currentIndex].id
        onRowsChanged: {
            const keep = selectedId          // a reset moves the selection
            if (model !== rows.length) model = rows.length
            const i = rows.findIndex(j => j.id === keep)
            currentIndex = i >= 0 ? i : Math.max(0, Math.min(currentIndex, rows.length - 1))
        }
        Component.onCompleted: { model = rows.length; currentIndex = 0 }
        spacing: flowing ? 8 : 16
        bottomMargin: Theme.bladed ? 12 : Theme.panes ? 124 : Theme.focus.offset
        MoreBelow { view: list; drop: 18 }
        keyNavigationEnabled: true
        Keys.onPressed: (event) => {
            Sounds.step(list, event, true)
            const job = rows[currentIndex]
            if (Buttons.is(event, Buttons.a) && job && page.pausable(job)) {
                page.shell.pauseDownload(confirm, job); event.accepted = true
            } else if (event.key === Buttons.x && job && page.live(job)) {
                // A download is asked about; anything else just stops.
                page.shell.cancelDownload(confirm, job)
                event.accepted = true
            } else if (event.key === Buttons.start && job && page.orderChoices(job).length) {
                sheet.title = job.title
                sheet.rows = page.orderChoices(job)
                sheet.show()
                event.accepted = true
            } else if (Buttons.is(event, Buttons.a) && job && page.retryable(job)) {
                page.shell.sendInstall(job.gameId, {})
                event.accepted = true
            } else if (event.key === Buttons.y) {
                Busy.run("clear-finished", qsTr("Clearing…"), "jobs.clearFinished", {}); event.accepted = true
            }
        }
        delegate: Rectangle {
            required property int index
            readonly property var modelData: list.rows[index] || ({})
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            readonly property string busy: Busy.text("job:" + modelData.id) || (!page.live(modelData) ? Busy.text("clear-finished") : "") || (page.retryable(modelData) ? Busy.text("install:" + modelData.gameId) : "")
            readonly property bool blocked: current && Theme.panes   // a block of the accent
            readonly property color ink: blocked ? Theme.selectedText : Theme.text
            readonly property color inkDim: blocked ? Theme.selectedTextDim : Theme.textDim
            width: list.width - (Theme.panes ? 0 : Theme.focus.offset)
            z: current ? 1 : 0
            height: jobWords.implicitHeight + 48
            radius: Theme.radius
            color: list.flowing || Theme.panes ? "transparent" : current ? Theme.surfaceHigh : Theme.surface
            border.width: current && !list.flowing && !Theme.panes ? 3 : 0
            border.color: Theme.accent
            ChosenBlock { anchors { fill: parent; rightMargin: Theme.chosenLift } visible: parent.blocked && !list.flowing }
            Text {   // how far it is, large
                id: percent
                anchors { right: parent.right; rightMargin: Theme.panes ? 24 : 32; verticalCenter: parent.verticalCenter }
                visible: (modelData.state === "running" || modelData.state === "paused") && modelData.progress > 0 && modelData.resumable !== false
                text: visible ? qsTr("%1%").arg(Format.number(modelData.progress * 100)) : ""
                color: modelData.state === "paused" ? inkDim : ink
                font.family: Theme.panes ? Theme.headingFont : Theme.displayFont
                font.pixelSize: Theme.panes ? Theme.textLarge : Theme.textTitle
                font.weight: Theme.panes ? Theme.headingWeight : Font.Bold
            }
            Column {
                id: jobWords
                anchors { left: parent.left; right: percent.visible ? percent.left : parent.right; verticalCenter: parent.verticalCenter; leftMargin: Theme.panes ? 24 : 32; rightMargin: 32 }
                spacing: 10
                Text {
                    width: parent.width
                    text: modelData.title || ""
                    textFormat: Text.PlainText
                    color: ink
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textBody
                    font.weight: Theme.panes ? Theme.labelWeight : Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: busy ? busy : modelData.state === "failed" ? qsTr("Failed: %1").arg(modelData.error)
                        : modelData.state === "queued" ? qsTr("Waiting")
                        : modelData.state === "paused" ? qsTr("Paused")
                        : modelData.state === "running" ? modelData.stage || qsTr("Working")
                        : modelData.state === "done" ? (modelData.kind === "uninstall" ? qsTr("Removed")
                                                       : modelData.kind === "move" ? qsTr("Moved") : qsTr("Installed"))
                        : qsTr("Cancelled")
                    color: busy || blocked ? inkDim : modelData.state === "failed" ? Theme.bad : modelData.state === "done" ? Theme.good : inkDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
                Facts {   // where it comes from, how much, how fast, how long, and its place in line
                    width: parent.width
                    ink: inkDim
                    glyph: blocked ? Theme.selectedTextDim : Theme.panes ? Theme.textDim : Theme.accentText
                    items: {
                        const j = modelData
                        const pid = (j.gameId || "").split(":")[0]
                        const queued = Backend.jobs.filter(x => x.state === "queued")
                        const place = j.state === "queued" ? queued.findIndex(x => x.id === j.id) + 1 : 0
                        const waiting = j.state === "paused" || j.state === "queued"
                        return [{ icon: "source", text: j.state === "running" ? "" : pid === "ports" ? qsTr("Port") : Format.providerName(pid) || "" },
                                { icon: "disk", text: j.state === "running" && j.downloaded > 0 && j.total > 0
                                    ? qsTr("%1 of %2").arg(Format.bytes(j.downloaded)).arg(Format.bytes(j.total)) : j.total > 0 ? Format.bytes(j.total) : "" },
                                { icon: "check", text: waiting && j.downloaded > 0 && j.resumable !== false ? qsTr("%1 kept").arg(Format.bytes(j.downloaded)) : "" },
                                { icon: "speed", text: j.state === "running" && j.rate > 0 ? Format.bytes(j.rate) + qsTr("/s") : "" },
                                { icon: "clock", text: Format.timeLeft(j) },
                                { icon: "sort", text: place === 1 ? qsTr("Next") : place > 1 ? qsTr("%1 in line").arg(Format.number(place)) : "" }]
                    }
                }
                ProgressStrip {
                    width: parent.width
                    height: 8
                    color: blocked ? Theme.selectedText : Theme.panes ? Theme.text : Theme.accent
                    visible: modelData.state === "running"
                    value: modelData.progress
                }
            }
        }
    }
    EdgeFade {
        id: listFade
        target: list
        topFadeHeight: list.contentY - list.originY > 2 ? 36 : 0
        fadeHeight: list.contentHeight + list.originY - list.contentY > list.height + 2 ? 48 : 0
    }
    Notice {
        visible: Backend.jobs.length === 0
        anchors.centerIn: parent
        emphasis: true
        text: qsTr("Nothing downloading")
        detail: qsTr("Games you install show their progress here.")
    }

    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: list }
    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: list }
}
