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
    property var hints: [{ button: "b", text: "Back" }]
    default property alias content: body.data
    property var aside: null
    readonly property int listWidth: aside ? Theme.hubListWidth : Theme.listWidth
    // The panel's least height: pages match it to their list so the two line up.
    property real asideMinHeight: 0
    readonly property rect area: frame.item ? frame.item.area : Qt.rect(Theme.margin, 192, width - 2 * Theme.margin, 700)

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.pop(); event.accepted = true }
    }
    // A theme drawn in big pixels (Theme.pixelate > 1): the page is rendered
    // that much smaller and blown up with hard edges.
    layer.enabled: Theme.pixelate > 1
    layer.smooth: false
    layer.textureSize: Qt.size(width / Theme.pixelate, height / Theme.pixelate)

    Loader {
        id: frame
        anchors.fill: parent
        source: Theme.part("Frame")
        onLoaded: item.page = page
    }
    FocusScope {
        id: body
        focus: true
        x: page.area.x
        y: page.area.y
        width: page.area.width
        height: page.area.height
    }
    DetailPanel {
        visible: !!page.aside
        x: body.x + page.listWidth + 48
        y: body.y
        width: body.width - page.listWidth - 48
        height: Math.min(body.height, Math.max(implicitHeight, page.asideMinHeight))
        detail: page.aside || {}
    }
}
