import QtQuick
import Mudos

// A panel from the right with a few settings, each opening its list of
// choices in place. rows: [{label, value (shown), choices: [{text, value}],
// current, pick: function(value)}] or [{label, action: function}].
FocusScope {
    id: sheet
    property var rows: []
    property string title: qsTr("Options")
    property var returnFocus: null
    property int open: -1          // row whose choices are shown, or -1
    visible: false
    z: 100                         // over the page's own hints, wherever it is declared
    // The top bar (drawn above every tab) steps back while a sheet is open.
    onVisibleChanged: {
        Ui.sheetsOpen = Math.max(0, Ui.sheetsOpen + (visible ? 1 : -1))
        Ui.modalShown(sheet, visible)
        // Shown again (its tab or page coming back): it has the controller.
        if (visible) Qt.callLater(() => { if (sheet.visible && !sheet.activeFocus) list.forceActiveFocus() })
    }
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
                text: r.label, detail: r.value || "", subtitle: r.subtitle || "",
                enabled: r.enabled !== false, danger: !!r.danger,
                action: () => {
                    if (r.action) { sheet.hide(); r.action(); return }
                    sheet.open = i
                    const at = r.choices.findIndex(c => c.value === r.current)
                    list.currentIndex = Math.max(0, at)
                }
            }))
        const row = rows[open]
        return row.choices.map(c => ({
            text: c.text,
            subtitle: c.subtitle || "",
            detail: c.value === row.current && !c.noCheck ? "✓" : (c.detail || ""),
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

    // It pours from the top right corner, where it sits.
    Pour { id: pour; shown: sheet.visible; card: pourCard; originX: pourCard.width; originY: 0; sound: "sheet" }
    Rectangle {
        // The whole window, whatever part of it the page has (Blades' page
        // sits between its edges).
        readonly property Item whole: sheet.Window.window ? sheet.Window.window.contentItem : null
        readonly property point from: whole && sheet.visible ? sheet.mapFromItem(whole, 0, 0) : Qt.point(0, 0)
        readonly property point to: whole && sheet.visible ? sheet.mapFromItem(whole, whole.width, whole.height) : Qt.point(sheet.width, sheet.height)
        x: from.x
        y: from.y
        width: to.x - from.x
        height: to.y - from.y
        color: Theme.scrim
        opacity: pour.dim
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
        transform: pour.scale
        opacity: pour.fade
        anchors { top: parent.top; right: parent.right; margins: 24 }
        width: 720
        // As tall as its rows and hints, up to the full screen (then the list scrolls).
        height: Math.min(parent.height - 48,
            heading.y + heading.height
            + (noteText.visible ? noteText.implicitHeight + 16 : 0)
            + 36 + list.contentHeight + 24 + hints.height + 56)
        Text {
            id: heading
            x: 56; y: 96
            text: sheet.open >= 0 ? sheet.rows[sheet.open].label : sheet.title
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textTitle
            font.weight: Font.DemiBold
            width: parent.width - 2 * x   // a long game title ends in "…", not off the panel
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
        Text {
            id: noteText
            readonly property string value: sheet.open >= 0 && sheet.rows[sheet.open] ? (sheet.rows[sheet.open].note || "") : ""
            visible: !!value
            x: 56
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
                      leftMargin: 40; rightMargin: 40; topMargin: 36; bottomMargin: 24 }
            interactive: true
            backed: false   // the card is its panel
            focus: true
            items: sheet.items
        }
        Text {   // the list goes on below
            visible: list.contentHeight > list.height + 4 && !list.atYEnd
            anchors { horizontalCenter: list.horizontalCenter; top: list.bottom; topMargin: -6 }
            text: "\u25BE"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        HintBar {
            id: hints
            anchors { right: parent.right; bottom: parent.bottom; margins: 56 }
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }
}
