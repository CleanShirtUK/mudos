import QtQuick
import Mudos

// Text that rolls when it changes (Liquid, Full motion): the old words go up
// and out, the new come up from below. The clock's minutes, a button hint's
// label. Otherwise it simply changes.
Item {
    id: roll
    property string text: ""
    property alias font: now.font
    property alias color: now.color
    property alias style: now.style
    property alias styleColor: now.styleColor
    readonly property bool rolls: Theme.surfaceStyle.material === "liquid" && Motion.full
    implicitWidth: now.implicitWidth
    implicitHeight: now.implicitHeight
    width: implicitWidth
    height: implicitHeight
    Behavior on implicitWidth { enabled: roll.rolls; NumberAnimation { duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }

    property real p: 1
    onTextChanged: {
        if (!rolls || !now.text) { now.text = text; return }
        was.text = now.text
        now.text = text
        rolling.restart()
    }
    Component.onCompleted: now.text = text
    NumberAnimation on p { id: rolling; running: false; from: 0; to: 1; duration: Motion.ms(320); easing.type: Easing.OutCubic }

    Text {
        id: was
        visible: roll.p < 1
        font: now.font
        color: now.color
        style: now.style
        styleColor: now.styleColor
        y: -roll.height * 0.6 * roll.p
        opacity: 1 - roll.p
    }
    Text {
        id: now
        y: roll.height * 0.6 * (1 - roll.p)
        opacity: roll.p
    }
}
