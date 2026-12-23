import QtQuick
import Mudos

// Liquid's side sheet: the Guide and Quick settings sit on one panel at the
// left, with the same title, the same hint pill at its foot and the same
// shade over what is behind it, so the two read as one thing.
//   SideSheet { title: "Quick settings"; hints: [...]; MenuList { anchors.fill: parent } }
// The frame (the shade and the panel) can be drawn once by a host that
// changes what is on it (GuideMenu): the guests leave drawFrame off, and
// only their words and rows change over, fading in (contentIn).
Item {
    id: sheet
    property string title: ""
    property string subtitle: ""
    property var hints: []
    property bool drawFrame: true
    // Where things go on the panel (the same numbers Quick settings uses).
    readonly property real margin: 24
    readonly property real panelWidth: 780
    readonly property real inset: 44
    default property alias content: body.data
    anchors.fill: parent

    // What is behind it (the game, Home) darkens towards the sheet.
    Rectangle {
        visible: sheet.drawFrame
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.85) }
            GradientStop { position: 0.45; color: Qt.rgba(0, 0, 0, 0.65) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.4) }
        }
    }
    PanelSurface {
        id: panel
        visible: sheet.drawFrame
        x: sheet.margin; y: sheet.margin
        width: sheet.panelWidth; height: sheet.height - 2 * sheet.margin
        // Denser than a page's panels: it sits over busy art and holds a lot.
        Rectangle { anchors.fill: parent; radius: Theme.radiusLarge; color: Qt.rgba(0, 0, 0, 0.5) }
    }

    Item {
        id: words
        anchors.fill: parent
        Column {
            id: header
            visible: sheet.title !== ""
            x: sheet.margin + sheet.inset; y: sheet.margin + 42
            width: sheet.panelWidth - 2 * sheet.inset
            spacing: 6
            Text {
                width: parent.width
                text: sheet.title
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            Text {
                visible: sheet.subtitle !== ""
                width: parent.width
                text: sheet.subtitle
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                elide: Text.ElideRight
            }
        }
        Item {
            id: body
            x: sheet.margin + sheet.inset
            y: header.visible ? header.y + header.height + 24 : sheet.margin + sheet.inset
            width: sheet.panelWidth - 2 * sheet.inset
            height: Math.max(0, sheetHints.y - y - 20)
        }
        HintBar {
            id: sheetHints
            hints: sheet.hints
            x: sheet.margin + sheet.inset
            y: sheet.height - sheet.margin - 44 - height
        }
    }

    // Shown again (or anew) on a frame drawn by its host: its words fade in.
    function contentIn() { if (Motion.full) { words.opacity = 0; fading.restart() } }
    NumberAnimation { id: fading; target: words; property: "opacity"; to: 1; duration: Motion.ms(220); easing.type: Easing.OutCubic }
    onVisibleChanged: if (visible && !drawFrame) contentIn()
    Component.onCompleted: if (visible && !drawFrame) contentIn()
}
