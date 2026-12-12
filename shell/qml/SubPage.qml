import QtQuick
import Mudos

// Every settings page: a title, B to go back, button hints, and optionally
// `aside`: a DetailPanel on the right about what is selected (lists then use
// `listWidth`, narrower to make room for it). The chrome around the content is
// the theme's layout (Theme.part("Frame")); it says where the content goes.
FocusScope {
    id: page
    property var shell
    property string title: ""
    property string subtitle: ""
    property var hints: [{ button: "b", text: "Back" }]
    default property alias content: body.data
    property var aside: null
    property var onBack: null
    property bool bare: false
    readonly property int listWidth: aside ? Theme.hubListWidth : (bare ? Math.round(width * 0.48) : Theme.listWidth)
    // The panel's least height: pages match it to their list so the two line up.
    property real asideMinHeight: 0
    readonly property rect area: bare ? Qt.rect(0, 0, width, height) : (frame.item ? frame.item.area : Qt.rect(Theme.margin, 192, width - 2 * Theme.margin, 700))

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (Buttons.is(event, Buttons.b)) {
            if (page.onBack && page.onBack()) { event.accepted = true; return }
            shell.pop(); event.accepted = true
        }
    }
    // A theme drawn in big pixels (Theme.pixelate > 1): the page is rendered
    // that much smaller and blown up with hard edges.
    layer.enabled: !bare && Theme.pixelate > 1
    layer.smooth: false
    layer.textureSize: Qt.size(width / Theme.pixelate, height / Theme.pixelate)

    Loader {
        id: frame
        anchors.fill: parent
        active: !page.bare
        source: Theme.part("Frame")
        onLoaded: item.page = page
    }
    // A frame drawn as a window (Aqua) gives its bounds: what a page draws past
    // its area (a grid to the edge, an options sheet's dimming) stops there.
    Item {
        id: clipper
        readonly property var bounds: frame.item && frame.item.bounds !== undefined ? frame.item.bounds : null
        x: bounds ? bounds.x : 0
        y: bounds ? bounds.y : 0
        width: bounds ? bounds.width : page.width
        height: bounds ? bounds.height : page.height
        clip: !!bounds
        FocusScope {
            id: body
            focus: true
            x: page.area.x - clipper.x
            y: page.area.y - clipper.y
            width: page.area.width
            height: page.area.height
        }
    }
    DetailPanel {
        visible: !!page.aside
        x: page.area.x + page.listWidth + 48
        y: page.area.y
        width: page.area.width - page.listWidth - 48
        height: Math.min(page.area.height, Math.max(implicitHeight, page.asideMinHeight))
        detail: page.aside || {}
    }
    // Touch-accessible Back pill (shown on handhelds or once touch input is used).
    Rectangle {
        visible: Ui.touchMode && !page.bare
        z: 50
        x: Theme.margin
        y: 36
        width: backRow.implicitWidth + 32
        height: 48
        radius: Theme.pill(48)
        color: Theme.fade(Theme.surfaceHigh, 0.88)
        border.color: Theme.glassRim
        border.width: 1
        Row {
            id: backRow
            anchors.centerIn: parent
            spacing: 8
            Text { text: "←"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.textBody; font.bold: true }
            Text { text: "Back"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.textSmall; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
        }
        TapHandler {
            onTapped: {
                if (page.onBack && page.onBack()) return
                if (page.shell) page.shell.pop()
            }
        }
    }
}
