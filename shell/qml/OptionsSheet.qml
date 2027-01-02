import QtQuick
import Mudos

// A panel from the right with a few settings, each opening its list of
// choices in place. rows: [{label, value (shown), choices: [{text, value}],
// current, pick: function(value)}] or [{label, action: function}].
FocusScope {
    id: sheet
    property var rows: []
    property string title: qsTr("Options")
    property string note: ""       // under the title
    property bool plain: false     // the page says the title already (hard-edged)
    property var returnFocus: null
    property int open: -1          // row whose choices are shown, or -1
    anchors { leftMargin: Ui.overLeft(parent); rightMargin: Ui.overRight(parent) }
    visible: false
    z: 100                         // over the page's own hints, wherever it is declared
    // The top bar (drawn above every tab) steps back while a sheet is open.
    onVisibleChanged: {
        Ui.sheetsOpen = Math.max(0, Ui.sheetsOpen + (visible ? 1 : -1))
        Ui.modalShown(sheet, visible)
        // Shown again (its tab or page coming back): it has the controller.
        if (visible) Qt.callLater(() => { if (sheet.visible && !sheet.activeFocus) list.forceActiveFocus() })
    }
    Component.onCompleted: { const over = Ui.whole(parent); if (over !== parent) parent = over }
    Component.onDestruction: {
        if (visible) Ui.sheetsOpen = Math.max(0, Ui.sheetsOpen - 1)
        Ui.modalShown(sheet, false)
    }

    property bool single: false    // opened straight at one row's choices: B closes
    // Opens on the first row that can be used (a greyed one says why, but is
    // not where the selection starts).
    function show() {
        single = false; open = -1; visible = true
        list.currentIndex = Math.max(0, rows.findIndex(r => r.enabled !== false))
        list.forceActiveFocus()
    }
    // Just one setting's choices, e.g. from a settings page's own list.
    function choose(row) {
        rows = [row]
        single = true
        open = 0
        visible = true
        list.currentIndex = Math.max(0, row.choices.findIndex(c => c.value === row.current))
        list.forceActiveFocus()
    }
    function hide() { visible = false; if (returnFocus) returnFocus.forceActiveFocus() }

    readonly property var items: {
        if (open < 0)
            return rows.map((r, i) => ({
                // What it is; what it is set to is a step in. Why, where it can't be used.
                // (`detail`, `inUse` and `says`: of a row that is itself a choice.)
                text: r.label, subtitle: r.enabled === false ? r.subtitle || "" : r.says || "", icon: r.icon || "",
                detail: r.detail || "", inUse: !!r.inUse,
                enabled: r.enabled !== false, danger: !!r.danger,
                action: () => {
                    if (r.stays) { r.action(); return }     // ticked where it stands
                    if (r.action) { sheet.hide(); r.action(); return }
                    sheet.open = i
                    const at = r.choices.findIndex(c => c.value === r.current)
                    list.currentIndex = Math.max(0, at)
                }
            }))
        const row = rows[open]
        return row.choices.map(c => ({
            heading: c.heading || "",
            text: c.text,
            subtitle: c.subtitle || "",
            detail: c.detail || "",
            inUse: c.value === row.current && !c.noCheck,
            enabled: c.enabled !== false,
            action: () => { const pick = row.pick; const val = c.value; sheet.hide(); pick(val) }
        }))
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) || event.key === Buttons.start) {
            if (open >= 0 && !single) { const was = open; open = -1; list.currentIndex = was }
            else hide()
        }
        // Modal: no key reaches the page behind. Bumpers used to switch the
        // tab under an open sheet, and the triggers its filters; back on the
        // tab, the sheet showed with the grid behind it holding the controller.
        event.accepted = true
    }

    // Hard-edged, the bar across the top stays as it is, over what is dimmed.
    readonly property int below: Theme.hard ? Theme.barHeight : 0
    readonly property bool headed: !Theme.panes || open >= 0 || !plain
    Pour { id: pour; shown: sheet.visible; sound: "sheet" }
    Rectangle {
        // The whole window, whatever part of it the page has (Blades' page
        // sits between its edges).
        readonly property Item whole: sheet.Window.window ? sheet.Window.window.contentItem : null
        readonly property point from: whole && sheet.visible ? sheet.mapFromItem(whole, 0, 0) : Qt.point(0, 0)
        readonly property point to: whole && sheet.visible ? sheet.mapFromItem(whole, whole.width, whole.height) : Qt.point(sheet.width, sheet.height)
        x: from.x
        y: from.y + sheet.below
        width: to.x - from.x
        height: to.y - from.y - sheet.below
        color: Theme.scrim
        opacity: pour.fade
        TapHandler {
            onTapped: {
                Ui.touchMode = true
                if (sheet.open >= 0 && !sheet.single) { const was = sheet.open; sheet.open = -1; list.currentIndex = was }
                else sheet.hide()
            }
        }
    }
    PanelSurface {
        id: pourCard
        opacity: pour.fade
        side: "right"
        anchors { top: parent.top; right: parent.right; margins: Theme.hard || Theme.layered ? 0 : 24; topMargin: Theme.hard ? sheet.below : Theme.layered ? 0 : 24 }
        width: 720
        // As tall as its rows and hints, up to the full screen (then the list scrolls).
        height: Theme.layered ? parent.height : Theme.hard ? parent.height - sheet.below : Math.min(parent.height - 48,
            heading.y + heading.height
            + (noteText.visible ? noteText.implicitHeight + 16 : 0)
            + 24 + list.contentHeight + list.topMargin + list.bottomMargin + 24 + hints.height + hints.anchors.bottomMargin)
        Text {
            id: heading
            visible: sheet.headed
            height: visible ? implicitHeight : 0
            x: 40; y: !visible ? 11 : Theme.bladed ? 112 - contentHeight : Theme.crossed ? 120 : Theme.hard ? 48 : 40   // in line with the rows' words
            text: sheet.open >= 0 ? sheet.rows[sheet.open].label : sheet.title
            textFormat: Text.PlainText
            color: Theme.barText
            font.family: Theme.panes ? Theme.headingFont : Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.weight: Theme.displayWeight
            width: parent.width - 2 * x   // a long game title ends in "…", not off the panel
            // Two lines, a size down, before it is cut: a long name stays readable.
            font.pixelSize: oneLine.width <= width && !Theme.panes ? Theme.textTitle : Theme.textLarge
            wrapMode: Text.WordWrap
            maximumLineCount: Theme.bladed ? 1 : 2
            elide: Text.ElideRight
            TextMetrics { id: oneLine; font.family: heading.font.family; font.pixelSize: Theme.textTitle; font.weight: heading.font.weight; text: heading.text }
        }
        Text {
            id: noteText
            readonly property string value: sheet.open >= 0 && sheet.rows[sheet.open] ? (sheet.rows[sheet.open].note || "") : sheet.open < 0 ? sheet.note : ""
            visible: !!value
            x: 40
            anchors.top: heading.bottom
            anchors.topMargin: 16
            width: parent.width - 2 * x
            text: value
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
        }
        MenuList {
            id: list
            anchors { left: parent.left; right: parent.right; top: noteText.visible ? noteText.bottom : heading.bottom; bottom: hints.top
                      leftMargin: 16; rightMargin: 16; topMargin: 24; bottomMargin: 24 }
            interactive: true
            backed: false   // the card is its panel
            focus: true
            items: sheet.items
        }
        HintBar {
            id: hints
            seated: true
            pill: !Theme.crossed
            ink: Theme.barText
            anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.hard ? 40 : 32; bottomMargin: Theme.hard ? 40 : 32 }
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }
}
