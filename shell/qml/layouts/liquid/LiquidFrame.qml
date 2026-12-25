import QtQuick
import QtQuick.Controls
import Mudos

// A sub-page floating cleanly over Main.qml's single live Backdrop (never
// spawning a second out-of-phase Backdrop), with a glass title pill at top and
// generous content area all the way down to the bottom margin.
Item {
    id: frame
    property var page
    // It ends clear above the button hints (48 up, about 60 tall).
    readonly property rect area: Qt.rect(Theme.margin, 184, width - 2 * Theme.margin, height - 184 - 124)

    // Subtle dark veil so lists & grids stay legible over the warm glowing
    // backdrop. The backdrop draws it (Ui.liquidVeil) while the page is on
    // screen, so the glass on the page bends the veiled backdrop, as seen.
    readonly property Item pageItem: frame.page || null
    readonly property bool showing: !!pageItem
        && (pageItem.StackView.view ? pageItem.StackView.status !== StackView.Inactive : pageItem.visible)
    readonly property bool inScene: !!Ui.liquidScene && Ui.liquidScene.Window.window === frame.Window.window
    function claim() {
        if (showing && inScene) Ui.liquidVeil = pageItem
        else if (Ui.liquidVeil === pageItem) Ui.liquidVeil = null
    }
    onShowingChanged: claim()
    onInSceneChanged: claim()
    Component.onCompleted: {
        claim()
        if (Motion.full) { unroll = 0; unrolling.start() }
    }
    Component.onDestruction: if (pageItem && Ui.liquidVeil === pageItem) Ui.liquidVeil = null
    Rectangle {
        anchors.fill: parent
        visible: !frame.inScene
        color: Qt.rgba(0.03, 0.02, 0.04, 0.42)
    }

    // The title's pill unrolls from a drop as the page opens (Liquid), the
    // title fading in behind it.
    property real unroll: 1
    SpringAnimation on unroll { id: unrolling; running: false; to: 1; spring: Motion.spring(3.2); damping: Motion.damping(0.5); epsilon: 0.002 }
    LiquidGlass {
        x: Theme.margin - 24; y: 46
        readonly property real full: Math.min(Math.max(title.implicitWidth, subtitle.visible ? subtitle.implicitWidth : 0) + 76, frame.width - 540)
        width: 92 + (full - 92) * Math.max(0, frame.unroll); height: 92
        frost: 6
    }
    Column {
        x: Theme.margin + 12; y: 46
        opacity: Math.max(0, Math.min(1, frame.unroll * 1.6 - 0.4))
        height: 92
        width: frame.width - 616
        readonly property bool hasSub: !!(frame.page && frame.page.subtitle)
        Text {
            id: title
            width: Math.min(implicitWidth, parent.width)
            height: parent.hasSub ? undefined : parent.height
            verticalAlignment: parent.hasSub ? Text.AlignBottom : Text.AlignVCenter
            text: frame.page ? frame.page.title : ""
            textFormat: Text.PlainText
            color: "white"
            fontSizeMode: Text.Fit
            minimumPixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
            maximumLineCount: parent.hasSub ? 1 : 2
            elide: Text.ElideRight
            font.family: Theme.displayFont
            font.pixelSize: parent.hasSub ? Theme.textLarge : Theme.textTitle
            font.weight: Font.Bold
            topPadding: parent.hasSub ? 10 : 0
        }
        Text {
            id: subtitle
            visible: parent.hasSub
            width: Math.min(implicitWidth, parent.width)
            text: frame.page ? frame.page.subtitle : ""
            textFormat: Text.PlainText
            color: Theme.textDim
            elide: Text.ElideRight
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 78 } }
    HintBar {
        visible: frame.page && frame.page.shownHints && frame.page.shownHints.length > 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: frame.page ? frame.page.shownHints : []
    }
}
