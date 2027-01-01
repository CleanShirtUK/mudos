import QtQuick
import Mudos
import "layouts/xmb" as Xmb

// The selected row's live state, beside a list (Tools, System): what it is,
// how it stands now, and for the phone link a code to scan.
// detail: { title, about, facts: [{ label, value, tone: "good"|"warn"|"bad"|"" }],
//           image: optional preview URL, compact: shorter preview layout,
//           qr: url to show as a QR code, qrCaption, note,
//           options: [{ text, value, detail, swatch, image, enabled, action }], current,
//           pick: function(value) }
// Options: what the chosen row can be set to. A or Right on the list goes into
// them (`enter`), B or Left goes back; A uses one. The one in use is marked.
Glass {
    id: panel
    property var detail: ({})
    readonly property var facts: detail.facts || []
    readonly property var options: detail.options || []
    readonly property bool backsContent: true
    // ---- choosing from the options ----
    property var origin: null      // the list it came from, while it is here
    readonly property bool choosing: !!origin
    function enter(list) {
        if (!options.length) return false
        origin = list
        list.choosing = true
        choices.currentIndex = Math.max(0, options.findIndex(o => "value" in o && o.value === detail.current))
        choices.forceActiveFocus()
        return true
    }
    function leave() {
        const to = origin
        origin = null
        if (!to) return
        to.choosing = false
        if (choices.activeFocus) to.forceActiveFocus()
    }
    onOptionsChanged: if (choosing && !options.length) leave()
    onVisibleChanged: if (choosing && !visible) leave()
    // The picture: of the option being looked at, or of the one in use.
    readonly property string picture: {
        const own = options.some(o => o.image) ? (choosing ? options[choices.currentIndex] : options.find(o => o.value === detail.current)) : null
        return own && own.image || detail.image || ""
    }
    light: true
    quiet: true
    property bool slides: false     // the cross: in from the right with the choices (SubPage)
    bare: slides
    readonly property bool sliding: slides && (choosing || !(detail.qr || detail.image))
    Xmb.XmbDusk { visible: panel.sliding; anchors.fill: parent }
    readonly property bool compact: !!detail.compact
    readonly property int pad: open ? 24 : compact ? 24 : Theme.inset   // inside its edge (none where it has no box)
    readonly property int apart: compact ? 16 : 24        // between its parts
    readonly property int padY: slides ? sliding ? 140 : 300 : open ? 0 : pad
    // What the content needs: lists beside it size the panel from this.
    readonly property int noteGap: Theme.panes ? 32 : apart
    implicitHeight: body.height + 2 * padY + (noteText.visible ? noteText.height + noteGap : 0)
    // The height it must fit in (0: none). Fact rows get shorter to fit, so
    // a long list never runs into the hint bar (Ready to play, onboarding).
    property real maxHeight: 0
    // Showing another thing (a different title or picture): its content
    // fades in, rather than swapping in place. The same thing updating (a
    // live value, a friend's status) does not fade.
    property real contentOpacity: 1
    property string shownKey: ""
    onDetailChanged: {
        const key = (detail.title || "") + "|" + (detail.image || "")
        if (key === shownKey) return
        if (shownKey !== "" && Motion.full) contentIn.restart()
        shownKey = key
    }
    // Grows and shrinks to the new content rather than jumping; what does
    // not fit yet is clipped while it grows.
    Behavior on height { enabled: Motion.full && panel.visible
        NumberAnimation { id: sizing; duration: Motion.moveTime; easing.type: Motion.curve } }
    clip: sizing.running
    NumberAnimation { id: contentIn; target: panel; property: "contentOpacity"; from: 0.2; to: 1
                      duration: Motion.settleTime; easing.type: Motion.curve }
    // The labels share one column, as wide as the longest (to half the panel),
    // and each value starts beside it: never across an empty gap.
    readonly property real labelWidth: {
        let widest = 0
        for (const f of facts) if (f.value !== "" || f.pending) widest = Math.max(widest, labelMetrics.advanceWidth(f.label || ""))
        return Math.min(Math.max(Theme.panes ? 256 : 0, Math.ceil(widest) + 2), body.width * 0.5)
    }
    FontMetrics { id: labelMetrics; font.family: Theme.font; font.pixelSize: Theme.textSmall }
    readonly property int factHeight: {
        const roomy = compact ? 40 : 52
        if (maxHeight <= 0 || facts.length === 0) return roomy
        const parts = [titleText, imageBox, aboutText, optionBox, qrRow].filter(item => item.visible)
        const others = 2 * padY + (noteText.visible ? noteText.height + noteGap : 0)
            + parts.reduce((sum, item) => sum + item.height, 0) + parts.length * body.spacing
        return Math.max(compact ? 32 : 40, Math.min(roomy, Math.floor((maxHeight - others) / facts.length)))
    }

    Column {
        id: body
        opacity: panel.contentOpacity
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: panel.pad; rightMargin: panel.pad; topMargin: panel.padY }
        spacing: panel.apart

        Text {
            id: titleText
            width: parent.width
            text: panel.detail.title || ""
            textFormat: Text.PlainText
            visible: text !== ""
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textLarge
            font.weight: Theme.headingWeight
            fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            wrapMode: Theme.panes ? Text.WordWrap : Text.NoWrap
            maximumLineCount: Theme.panes ? 2 : 1
            elide: Text.ElideRight
        }
        Loader {
            id: imageBox
            readonly property bool banner: !!panel.detail.banner
            // As wide as the panel, under what is said of it (the column puts it
            // above otherwise).
            transform: Translate { y: imageBox.banner && aboutText.visible ? aboutText.height + body.spacing : 0 }
            width: Theme.panes && !banner ? Math.min(480, parent.width) : parent.width
            height: banner ? 190 : Theme.panes ? width * 9 / 16 : Math.min(panel.compact ? 190 : 220, width * 9 / 16)
            active: !!panel.picture
            visible: active && !!item && item.hasImage
            sourceComponent: Rounded {
                property bool hasImage: preview.status === Image.Ready || preview.status === Image.Loading
                Image {
                    id: preview
                    anchors.fill: parent
                    source: panel.picture
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: true
                    sourceSize.width: Math.ceil(width)
                }
            }
        }
        Text {
            id: aboutText
            transform: Translate { y: imageBox.banner && imageBox.visible ? -imageBox.height - body.spacing : 0 }
            width: parent.width
            visible: text !== "" && !panel.slides
            text: panel.detail.about || ""
            textFormat: panel.compact ? Text.PlainText : Text.AutoText
            maximumLineCount: panel.compact ? 4 : 2147483647
            elide: panel.compact ? Text.ElideRight : Text.ElideNone
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: panel.compact || Theme.panes ? Theme.textSmall : Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: Theme.panes ? 1 : 1.15
        }
        Column {
            width: parent.width
            visible: panel.facts.length > 0 && !panel.slides
            Repeater {
                model: panel.facts
                Item {
                    id: factRow
                    required property var modelData
                    required property int index
                    readonly property bool alone: modelData.value === "" && !modelData.pending
                    width: parent.width
                    height: panel.factHeight
                    Text {
                        id: label
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        width: factRow.alone ? parent.width : panel.labelWidth
                        text: modelData.label
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                    // A value not known yet ({pending: true}): a placeholder
                    // line where it will be.
                    Placeholder {
                        visible: !!modelData.pending
                        shape: "line"
                        anchors { left: label.right; leftMargin: 24; verticalCenter: parent.verticalCenter }
                        width: Math.min(120, parent.width * 0.3)
                        height: 12
                    }
                    Text {
                        id: valueText
                        visible: !modelData.pending
                        anchors { left: label.right; leftMargin: 24; right: parent.right
                                  verticalCenter: parent.verticalCenter }
                        text: modelData.value ?? ""
                        textFormat: panel.compact ? Text.PlainText : Text.AutoText
                        color: modelData.tone === "good" ? Theme.good : modelData.tone === "warn" ? Theme.warn
                             : modelData.tone === "bad" ? Theme.bad : Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Theme.panes ? Font.Normal : Font.DemiBold
                        fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                }
            }
        }
        Item {
            id: optionBox
            visible: panel.options.length > 0
            width: parent.width
            height: choices.height
            MenuList {
                id: choices
                // Their words line up with the panel's.
                readonly property int out: 24
                readonly property real used: {
                    const parts = [titleText, imageBox, aboutText, qrRow].filter(item => item.visible)
                    return parts.reduce((sum, item) => sum + item.height, 0) + parts.length * body.spacing
                }
                readonly property real most: panel.maxHeight > 0 ? panel.maxHeight - 2 * panel.padY - used
                    - (noteText.visible ? noteText.height + panel.noteGap : 0) : 100000
                x: -out
                width: parent.width + 2 * out
                height: Math.max(Theme.row, Math.min(contentHeight + topMargin + bottomMargin, most))
                backed: false
                items: panel.options.map(o => ({
                    text: o.text, detail: o.detail || "", swatch: o.swatch || "", icon: o.icon || "",
                    enabled: o.enabled !== false, busy: o.busy || "",
                    inUse: "value" in o && o.value === panel.detail.current,
                    action: () => {
                        if (o.action) o.action()
                        else if (panel.detail.pick && o.value !== panel.detail.current) panel.detail.pick(o.value)   // the one in use: nothing to change
                    }
                }))
                onActiveFocusChanged: if (!activeFocus && panel.choosing) Qt.callLater(() => {
                    // The controller went elsewhere (a page on top keeps it here).
                    if (!choices.activeFocus && panel.origin && panel.origin.activeFocus) panel.leave()
                })
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.b) || event.key === Qt.Key_Left) { Sounds.play("move"); panel.leave(); event.accepted = true }
                    else if (event.key === Qt.Key_Up || event.key === Qt.Key_Right) event.accepted = true   // no way out at the ends
                }
            }
        }
        Row {
            id: qrRow
            visible: !!panel.detail.qr
            spacing: 32
            Rectangle {   // quiet zone: scanners need white around the code
                width: panel.detail.qrSize || 232
                height: width
                radius: Theme.corner(12)
                color: "white"
                Image {
                    anchors.centerIn: parent
                    width: parent.width - 2 * (panel.detail.qrSize ? 24 : 16)
                    height: width
                    source: panel.detail.qr ? "image://qr/" + encodeURIComponent(panel.detail.qr) : ""
                    smooth: false
                }
            }
            Text {
                width: body.width - 232 - 32
                anchors.verticalCenter: parent.verticalCenter
                text: panel.detail.qrCaption || ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
    }
    Text {   // a closing remark, kept to the bottom, but never over the facts
        id: noteText
        opacity: panel.contentOpacity
        anchors { left: parent.left; right: parent.right; leftMargin: panel.pad; rightMargin: panel.pad }
        y: Theme.panes ? body.y + body.height + panel.noteGap : Math.max(body.y + body.height + panel.apart, panel.height - panel.pad - height)
        visible: text !== ""
        text: panel.detail.note || ""
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
    }
}
