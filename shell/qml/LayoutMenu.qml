import QtQuick
import Mudos

// A game layout's touch and radial menus (a Steam layout's), drawn over the
// game while a trackpad or stick holds one open: the input engine picks the
// item (inputd's layout.rs) and says which (Gamepad.engineMenu); this only
// shows it. A left trackpad's or stick's menu sits on the left, a right's on
// the right. Never takes focus or input.
Item {
    id: root
    // "<pad id>:<source>" -> the engine's menu event, for every open menu.
    property var menus: ({})

    function update(m) {
        const next = Object.assign({}, menus)
        if (m.source === undefined) {
            // Every menu of that pad closes (the game lost it).
            for (const k of Object.keys(next)) if (k.startsWith(m.id + ":")) delete next[k]
        } else if (m.open) {
            next[m.id + ":" + m.source] = m
        } else {
            delete next[m.id + ":" + m.source]
        }
        menus = next
    }

    Repeater {
        model: Object.keys(root.menus)
        delegate: Item {
            id: menu
            required property string modelData
            readonly property var m: root.menus[modelData] || ({})
            readonly property bool leftSide: (m.source || "").startsWith("left")
            readonly property bool centre: m.source === "centerPad"
            readonly property int count: m.count || 0
            readonly property var labels: m.labels || []
            function label(i) {
                const t = labels[i] || ""
                return t !== "" ? t : Format.number(i + 1)
            }
            width: m.kind === "radial" ? 460 : Math.min(640, (m.cols || 1) * 150 + 24)
            height: m.kind === "radial" ? 460 : (m.rows || 1) * 110 + 24
            anchors.verticalCenter: parent.verticalCenter
            x: centre ? (root.width - width) / 2 : leftSide ? root.width * 0.08 : root.width * 0.92 - width

            // Radial: a ring of items clockwise from the top.
            Rectangle {
                visible: menu.m.kind === "radial"
                anchors.fill: parent
                radius: width / 2
                color: Qt.rgba(0.06, 0.07, 0.09, 0.82)
                border.color: Qt.rgba(1, 1, 1, 0.18)
                border.width: 1
                Repeater {
                    model: menu.m.kind === "radial" ? menu.count : 0
                    delegate: Rectangle {
                        required property int index
                        readonly property real angle: index * 2 * Math.PI / menu.count
                        readonly property bool chosen: menu.m.at === index
                        width: 132
                        height: 64
                        radius: 14
                        x: parent.width / 2 + Math.sin(angle) * parent.width * 0.33 - width / 2
                        y: parent.height / 2 - Math.cos(angle) * parent.height * 0.33 - height / 2
                        color: chosen ? Theme.accent : Qt.rgba(1, 1, 1, 0.08)
                        scale: chosen ? 1.08 : 1
                        Behavior on scale { NumberAnimation { duration: 80 } }
                        Text {
                            anchors.fill: parent
                            anchors.margins: 6
                            text: menu.label(index)
                            color: "white"
                            font.pixelSize: 22
                            font.weight: parent.chosen ? Font.DemiBold : Font.Normal
                            wrapMode: Text.Wrap
                            elide: Text.ElideRight
                            maximumLineCount: 2
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
            }

            // Touch menu: a grid, as the trackpad is divided.
            Rectangle {
                visible: menu.m.kind !== "radial"
                anchors.fill: parent
                radius: 22
                color: Qt.rgba(0.06, 0.07, 0.09, 0.82)
                border.color: Qt.rgba(1, 1, 1, 0.18)
                border.width: 1
                Grid {
                    anchors.centerIn: parent
                    columns: menu.m.cols || 1
                    spacing: 8
                    Repeater {
                        model: menu.m.kind !== "radial" ? menu.count : 0
                        delegate: Rectangle {
                            required property int index
                            readonly property bool chosen: menu.m.at === index
                            width: (menu.width - 24 - ((menu.m.cols || 1) - 1) * 8) / (menu.m.cols || 1)
                            height: 102
                            radius: 14
                            color: chosen ? Theme.accent : Qt.rgba(1, 1, 1, 0.08)
                            Text {
                                anchors.fill: parent
                                anchors.margins: 8
                                text: menu.label(index)
                                color: "white"
                                font.pixelSize: 22
                                font.weight: parent.chosen ? Font.DemiBold : Font.Normal
                                wrapMode: Text.Wrap
                                elide: Text.ElideRight
                                maximumLineCount: 2
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                        }
                    }
                }
            }
        }
    }
}
