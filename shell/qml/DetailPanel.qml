import QtQuick
import Mudos

// The selected row's live state, beside a list (Tools, System): what it is,
// how it stands now, and for the phone link a code to scan.
// detail: { title, about, facts: [{ label, value, tone: "good"|"warn"|"bad"|"" }],
//           qr: url to show as a QR code, qrCaption, note }
Glass {
    id: panel
    property var detail: ({})
    readonly property var facts: detail.facts || []
    light: true
    // What the content needs: lists beside it size the panel from this.
    implicitHeight: body.height + 96 + (noteText.visible ? noteText.height + 56 : 0)

    Column {
        id: body
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 48 }
        spacing: 28

        Text {
            width: parent.width
            text: panel.detail.title || ""
            visible: text !== ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: panel.detail.about || ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: 1.15
        }
        Column {
            width: parent.width
            visible: panel.facts.length > 0
            Repeater {
                model: panel.facts
                Item {
                    required property var modelData
                    required property int index
                    width: parent.width
                    height: 64
                    Rectangle {   // hairline between facts
                        visible: index > 0
                        width: parent.width
                        height: 1
                        color: Theme.fade(Theme.text, 0.1)
                    }
                    Text {
                        id: label
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        width: parent.width * 0.42
                        text: modelData.label
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                    Text {
                        anchors { left: label.right; leftMargin: 16; right: parent.right
                                  verticalCenter: parent.verticalCenter }
                        horizontalAlignment: Text.AlignRight
                        text: modelData.value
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
        anchors { left: parent.left; right: parent.right; leftMargin: 48; rightMargin: 48 }
        y: Math.max(body.y + body.height + 28, panel.height - 48 - height)
        visible: text !== ""
        text: panel.detail.note || ""
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
    }
}
