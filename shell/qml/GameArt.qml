import QtQuick
import Mudos

// Shows the best artwork available for `kind`, and a designed placeholder
// (provider colour, icon, title) when there is none, so no card is ever blank.
Item {
    id: root
    property var art: ({})
    property string title: ""
    property string provider: ""
    property string kind: "cover"      // cover (portrait) | hero (wide)
    // Room kept clear at the foot for something drawn over it (a card's badge).
    property real footReserve: 0
    // Fixed decode cap decoupled from live animated width/height so animated
    // tiles (like Aqua's swelling dock icons) never reload/flicker mid-animation.
    property size decodeSize: kind === "hero" ? Qt.size(1920, 1080) : Qt.size(300, 450)

    function artUrl(u) {
        if (!u) return ""
        return (u.startsWith("http://") || u.startsWith("https://"))
               ? "image://art/" + encodeURIComponent(u) : u
    }
    // The first choice not known to fail (Ui.missingArt): a 404 is asked for
    // once a session, then the next kind of art, or the placeholder, is used.
    property int failures: 0
    readonly property string source: {
        failures   // re-evaluated after a failure
        const a = art || {}
        const choices = kind === "hero" ? [a.hero, a.landscape, a.cover] : [a.cover]
        return choices.find(u => u && !Ui.artMissing(u)) || ""
    }
    readonly property bool ready: image.status === Image.Ready
    // The placeholder's title: at once when there is no art to wait for, else
    // only if the art is slow to come. A view handing its cards new games (a
    // chip change) would otherwise fit every title to its card (several
    // layouts each) for the frame or two before cached art arrives.
    property bool slow: false
    onSourceChanged: slow = false
    Timer { interval: 250; running: image.status === Image.Loading; onTriggered: root.slow = true }
    readonly property bool titled: !ready && (slow || image.status !== Image.Loading)

    Rectangle {
        anchors.fill: parent
        visible: !root.ready
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.lighter(Theme.providerColor(root.provider), Theme.placeholder.lift) }
            GradientStop { position: 1; color: Qt.darker(Theme.providerColor(root.provider), Theme.placeholder.shade) }
        }
        Rectangle {   // gel shine across the top
            visible: Theme.placeholder.shine > 0
            anchors { left: parent.left; right: parent.right; top: parent.top }
            height: parent.height * 0.42
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, Theme.placeholder.shine) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, Theme.placeholder.shine / 14) }
            }
        }
        Image {
            anchors.fill: parent
            visible: icon.status !== Image.Ready
            source: root.kind === "hero"
                ? "qrc:/qt/qml/Mudos/assets/game-hero-placeholder.svg"
                : "qrc:/qt/qml/Mudos/assets/game-cover-placeholder.svg"
            sourceSize: root.kind === "hero" ? Qt.size(960, 540) : Qt.size(300, 450)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            smooth: true
        }
        Image {
            id: icon
            readonly property bool hero: root.kind === "hero"
            anchors.centerIn: parent
            // Heroes sit behind text on the left, so keep the icon to the right.
            anchors.horizontalCenterOffset: hero ? parent.width * 0.24 : 0
            anchors.verticalCenterOffset: -parent.height * (hero ? 0.08 : 0.12)
            width: Math.min(parent.width, parent.height) * (hero ? 0.32 : 0.38)
            height: width
            source: root.artUrl((root.art && root.art.icon) || "")
            sourceSize: Qt.size(256, 256)
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            smooth: true
        }
        Text {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 18
                      bottomMargin: 18 + root.footReserve }
            text: root.titled ? root.title : ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: root.kind === "hero" ? Theme.textTitle : Theme.textBody
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            horizontalAlignment: icon.status === Image.Ready ? Text.AlignHCenter : Text.AlignLeft
        }
    }
    Image {
        id: image
        anchors.fill: parent
        source: root.artUrl(root.source)
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        sourceSize: root.decodeSize
        onStatusChanged: if (status === Image.Error) { Ui.markArtMissing(root.source); root.failures++ }   // the address as chosen (Qt reports it re-encoded)
        opacity: ready ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
    }
}
