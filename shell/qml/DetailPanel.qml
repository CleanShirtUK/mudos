import QtQuick
import Mudos

// The selected row's live state, beside a list (Tools, System): what it is,
// how it stands now, and for the phone link a code to scan.
// detail: { title, about, facts: [{ label, value, tone: "good"|"warn"|"bad"|"" }],
//           image: optional preview URL, compact: shorter preview layout,
//           qr: url to show as a QR code, qrCaption, note }
Glass {
    id: panel
    property var detail: ({})
    readonly property var facts: detail.facts || []
    light: true
    readonly property bool compact: !!detail.compact
    readonly property int pad: compact ? 24 : 32          // inside its edge
    readonly property int apart: compact ? 16 : 24        // between its parts
    // What the content needs: lists beside it size the panel from this.
    implicitHeight: body.height + 2 * pad + (noteText.visible ? noteText.height + apart : 0)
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
    readonly property int factHeight: {
        const roomy = compact ? 44 : 64
        if (maxHeight <= 0 || facts.length === 0) return roomy
        const parts = [titleText, imageBox, aboutText, qrRow].filter(item => item.visible)
        const others = 2 * pad + (noteText.visible ? noteText.height + apart : 0)
            + parts.reduce((sum, item) => sum + item.height, 0) + parts.length * body.spacing
        return Math.max(compact ? 32 : 40, Math.min(roomy, Math.floor((maxHeight - others) / facts.length)))
    }

    Column {
        id: body
        opacity: panel.contentOpacity
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.pad }
        spacing: panel.apart

        Text {
            id: titleText
            width: parent.width
            text: panel.detail.title || ""
            textFormat: Text.PlainText
            visible: text !== ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
        Loader {
            id: imageBox
            width: parent.width
            height: Math.min(panel.compact ? 190 : 220, width * 9 / 16)
            active: !!panel.detail.image
            visible: active && !!item && item.hasImage
            sourceComponent: Rounded {
                property bool hasImage: preview.status === Image.Ready || preview.status === Image.Loading
                Image {
                    id: preview
                    anchors.fill: parent
                    source: panel.detail.image || ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: true
                    sourceSize.width: Math.ceil(width)
                }
            }
        }
        Text {
            id: aboutText
            width: parent.width
            visible: text !== ""
            text: panel.detail.about || ""
            textFormat: panel.compact ? Text.PlainText : Text.AutoText
            maximumLineCount: panel.compact ? 4 : 2147483647
            elide: panel.compact ? Text.ElideRight : Text.ElideNone
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: panel.compact ? Theme.textSmall : Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: 1.15
        }
        Column {
            width: parent.width
            visible: panel.facts.length > 0
            Repeater {
                model: panel.facts
                Item {
                    id: factRow
                    required property var modelData
                    required property int index
                    readonly property bool alone: modelData.value === "" && !modelData.pending
                    readonly property real avail: Math.max(0, width - 16)
                    readonly property real labelWidth: {
                        if (alone) return width
                        if (modelData.pending) return Math.round(width * 0.6)
                        const lw = labelMetrics.width, vw = valueMetrics.width
                        if (lw + vw <= avail) return lw
                        if (vw <= avail * 0.45) return avail - vw
                        if (lw <= avail * 0.55) return lw
                        return Math.round(avail * (lw / Math.max(1, lw + vw)))
                    }
                    TextMetrics {
                        id: labelMetrics
                        font: label.font
                        text: label.text
                    }
                    TextMetrics {
                        id: valueMetrics
                        font: valueText.font
                        text: valueText.text
                    }
                    width: parent.width
                    height: panel.factHeight
                    Rectangle {   // hairline between facts
                        visible: index > 0
                        width: parent.width
                        height: 2   // under 1 it falls between the pixels of a small screen
                        color: Theme.fade(Theme.text, 0.1)
                    }
                    Text {
                        id: label
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        width: factRow.labelWidth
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
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        width: Math.min(120, parent.width * 0.3)
                        height: 12
                    }
                    Text {
                        id: valueText
                        visible: !modelData.pending
                        anchors { left: label.right; leftMargin: 16; right: parent.right
                                  verticalCenter: parent.verticalCenter }
                        horizontalAlignment: Text.AlignRight
                        text: modelData.value
                        textFormat: panel.compact ? Text.PlainText : Text.AutoText
                        color: modelData.tone === "good" ? Theme.good : modelData.tone === "warn" ? Theme.warn
                             : modelData.tone === "bad" ? Theme.bad : Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Font.DemiBold
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                }
            }
        }
        Row {
            id: qrRow
            visible: !!panel.detail.qr
            spacing: 32
            Rectangle {   // quiet zone: scanners need white around the code
                width: 232
                height: 232
                radius: 12
                color: "white"
                Image {
                    anchors.centerIn: parent
                    width: 200
                    height: 200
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
        y: Math.max(body.y + body.height + panel.apart, panel.height - panel.pad - height)
        visible: text !== ""
        text: panel.detail.note || ""
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
    }
}
