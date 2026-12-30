import QtQuick
import Mudos

// Short notices in the top-right corner. Never take focus.
Item {
    id: root
    // sound: the toast's own sound (toast-friend, achievement, install-done…);
    // otherwise toast, or error for a bad one.
    // hold: how long it stays, in ms (a more urgent one stays longer).
    function show(text, kind, artwork, sound, hold) {
        model.append({ text: text, kind: kind, artwork: artwork || "", until: Date.now() + (hold || 5000), leaving: false })
        if (model.count > 4) model.remove(0)
        expiry.restart()
        Sounds.play(sound || (kind === "bad" ? "error" : "toast"))
    }
    ListModel { id: model }
    readonly property bool blade: Theme.layout === "blades"
    readonly property int drain: Motion.full ? 360 : 0
    Timer {
        id: expiry
        interval: 500
        repeat: true
        onTriggered: {
            // Each drains away (leaving) before it goes, the rest sliding up.
            const now = Date.now()
            for (let i = model.count - 1; i >= 0; i--) {
                const over = now - model.get(i).until
                if (over > root.drain) model.remove(i)
                else if (over > 0) model.setProperty(i, "leaving", true)
            }
            if (!model.count) stop()
        }
    }
    Column {
        width: 720
        anchors {
            top: root.blade ? undefined : parent.top
            right: root.blade ? undefined : parent.right
            topMargin: 120
            rightMargin: Theme.margin
            bottom: root.blade ? parent.bottom : undefined
            horizontalCenter: root.blade ? parent.horizontalCenter : undefined
            bottomMargin: 164
        }
        spacing: 12
        // Liquid: the others slide to their new place when one comes or goes.
        move: Transition { enabled: Motion.full; NumberAnimation { properties: "y"; duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
        Repeater {
            model: model
            Rectangle {
                id: notice
                required property string text
                required property string kind
                required property string artwork
                required property bool leaving
                // Room for its picture from the start (it does not widen when
                // the picture arrives): an empty square until then.
                readonly property int inset: artwork !== "" ? 80 : 0
                // Liquid: it pours in from the right, a bead that finds its
                // width, and drains away again before it goes.
                property real pour: Motion.full ? 0 : 1
                Component.onCompleted: if (Motion.full) pouring.start()
                SpringAnimation on pour { id: pouring; running: false; to: 1; spring: Motion.spring(3.6); damping: Motion.damping(0.42); epsilon: 0.002 }
                onLeavingChanged: if (leaving && Motion.full) { pouring.stop(); draining.start() }
                NumberAnimation on pour { id: draining; running: false; to: 0; duration: Motion.ms(340); easing.type: Easing.InCubic }
                opacity: Math.max(0, Math.min(1, pour * 1.6))
                anchors.right: root.blade ? undefined : parent.right
                anchors.horizontalCenter: root.blade ? parent.horizontalCenter : undefined
                transform: [
                    Scale { origin.x: notice.blade ? notice.width / 2 : notice.width; origin.y: notice.height / 2; xScale: 0.25 + 0.75 * notice.pour; yScale: 0.6 + 0.4 * Math.min(1, notice.pour * 1.3) },
                    Translate { x: notice.blade ? 0 : 60 * (1 - notice.pour); y: notice.blade ? 24 * (1 - notice.pour) : 0 }
                ]
                Placeholder {
                    x: 24
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 64
                    shape: "card"
                    visible: parent.artwork !== "" && picture.status !== Image.Ready
                }
                readonly property bool blade: Theme.layout === "blades"
                Image {
                    id: picture
                    x: 24
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 64
                    sourceSize: Qt.size(128, 128)
                    source: parent.artwork
                    asynchronous: true
                    visible: status === Image.Ready
                    fillMode: Image.PreserveAspectFit
                }
                PanelSurface { anchors.fill: parent; radius: parent.radius; bladeForm: "notice"; z: -1 }
                width: Math.min(720, Math.ceil(label.lineCount > 1 && label.paintedWidth > 0 ? label.paintedWidth : label.implicitWidth) + 64 + inset)
                height: Math.max(label.implicitHeight + 36, inset + 12)
                // A pill for one line; wrapped text needs corners it fits in.
                radius: blade ? 4 : label.lineCount > 1 ? Theme.radius : Theme.pill(height)
                color: "transparent"
                border.width: 2
                border.color: blade ? "#c6cdd2" : kind === "bad" ? Theme.bad : kind === "good" ? Theme.good
                            : kind === "warn" ? Theme.warn : Theme.glassRim
                Rectangle {
                    visible: notice.blade
                    anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
                    width: 6
                    color: notice.kind === "bad" ? "#a6352d" : notice.kind === "warn" ? "#946018" : Theme.accent
                }
                Text {
                    id: label
                    anchors.verticalCenter: parent.verticalCenter
                    x: 32 + parent.inset
                    width: Math.min(implicitWidth, 656 - parent.inset)
                    text: parent.text
                    color: notice.blade ? "#1a2024" : Theme.text
                    wrapMode: Text.WordWrap
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }
        }
    }
}
