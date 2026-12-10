import QtQuick
import QtQuick.Effects
import Mudos

// Saturated light drifting behind everything, and the selected game's art
// over it: what all the glass bends. The console window's first backdrop
// lends it to the glass as Ui.liquidScene.
Item {
    id: root
    Item {
        id: scene
        anchors.fill: parent
        Rectangle { anchors.fill: parent; color: Qt.darker(Theme.accent, 3.2) }
        Item {
            id: blobs
            anchors.fill: parent
            layer.enabled: true
            layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 64 }
            Repeater {
                model: [{ c: Theme.accent, x: 0.15, y: 0.2, s: 0.55, d: 17000 },
                        { c: Theme.accent2, x: 0.75, y: 0.15, s: 0.5, d: 21000 },
                        { c: Qt.lighter(Theme.accent, 1.4), x: 0.6, y: 0.8, s: 0.6, d: 19000 },
                        { c: "#ff5fa2", x: 0.1, y: 0.85, s: 0.4, d: 23000 }]
                Rectangle {
                    required property var modelData
                    width: root.width * modelData.s; height: width; radius: width / 2
                    color: modelData.c
                    opacity: 0.75
                    property real t: 0
                    x: root.width * modelData.x - width / 2 + Math.sin(t) * 140
                    y: root.height * modelData.y - height / 2 + Math.cos(t * 1.3) * 90
                    NumberAnimation on t { from: 0; to: Math.PI * 2; duration: modelData.d; loops: Animation.Infinite
                                           running: !Gamescope.gameInFront }
                }
            }
        }
        GameArt {   // the game the home screen is on
            id: hero
            anchors.fill: parent
            kind: "hero"
            visible: !!Ui.liquidHero
            art: Ui.liquidHero ? Ui.liquidHero.art : ({})
            title: ""
            provider: Ui.liquidHero ? Ui.liquidHero.provider : ""
            // Pages over home sit on their own glass panels: the art steps
            // back so a busy picture does not show through the text.
            opacity: !visible ? 0 : Ui.pagesOpen > 0 ? 0.3 : 1
            Behavior on opacity { NumberAnimation { duration: 400 } }
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.15) }
                GradientStop { position: 0.6; color: Qt.rgba(0, 0, 0, 0.05) }
                GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.55) }
            }
        }
    }
    ShaderEffectSource {
        id: source
        sourceItem: scene
        live: !Gamescope.gameInFront
        hideSource: false
        visible: false
    }
    Component.onCompleted: if (!Ui.liquidScene) Ui.liquidScene = source
    Component.onDestruction: if (Ui.liquidScene === source) Ui.liquidScene = null
}
