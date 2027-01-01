import QtQuick
import Mudos

// A game in the store: every store that sells it, with its price. The
// selected store's page is a QR code: buying happens on the phone, where the
// player is already signed in. Nothing here signs in to a store.
SubPage {
    id: page
    property var game: ({})          // what the shelf knew: title, offers, art
    property var info: null          // the full page from the daemon
    property bool asked: false       // it answered, with that or without
    readonly property var full: info || game
    readonly property var offers: full.offers || []
    readonly property var owned: full.owned || []
    readonly property var selected: offers[menu.currentIndex] || null
    title: game.title || qsTr("Store")
    zone: "store"
    hints: [{ button: "b", text: qsTr("Back") }]

    readonly property var storeNames: ({ steam: "Steam", epic: "Epic Games Store", gog: "GOG" })
    function storeName(id) { return storeNames[id] || Format.providerName(id) }
    function date(iso) { return iso ? Format.date(new Date(iso)) : "" }

    // One line beside the store's name: what it costs, and why that is good.
    function price(o) {
        if (owned.indexOf(o.store) >= 0) return qsTr("Owned")
        if (o.freeToKeep && !(o.until && !isNaN(Date.parse(o.until)) && Date.parse(o.until) <= Date.now()))
            return qsTr("Free to keep until %1").arg(date(o.until))
        if (full.freeFrom && o.store === "epic") return qsTr("%1, free from %2").arg(o.price).arg(date(full.freeFrom))
        if (o.cents < 0) return qsTr("See the store")
        return o.discount > 0 ? qsTr("%1, was %2 (−%3%)").arg(o.price).arg(o.original).arg(Format.number(o.discount)) : o.price
    }

    function how(o) {
        return owned.indexOf(o.store) >= 0 ? qsTr("You already own it here.")
            : o.cents < 0 ? qsTr("Scan the code with your phone to see the price and buy it. The game appears in Owned once it's yours.")
            : o.free ? qsTr("Scan the code with your phone to get it. The game appears in Owned once it's yours.")
            : qsTr("Scan the code with your phone to buy it. The game appears in Owned once it's yours.")
    }
    aside: selected ? {
        title: storeName(selected.store),
        about: how(selected),
        facts: selected.discount > 0 && selected.until ? [{ label: qsTr("Price until"), value: date(selected.until) }] : [],
        qr: selected.url, qrSize: 332
    } : null
    asideMinHeight: 640

    Component.onCompleted: Backend.call("store.game", { title: game.title, offers: game.offers || [], art: game.art || {} },
                                        (r, err) => { page.asked = true; if (!err) page.info = r })

    // The hero art, faint behind everything. Under Liquid it is whole and
    // shaded instead of see-through, and the page's glass refracts it (PageArt).
    PageArt {
        id: pageArt
        owner: page
        visible: !Theme.panes
        clip: true
        opacity: hero.status === Image.Ready ? (liquid ? 1 : 0.22) : 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        Image {
            id: hero
            anchors.fill: parent
            source: (page.full.art || {}).hero || (page.full.art || {}).wide || ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }
        Rectangle {
            anchors.fill: parent
            visible: pageArt.liquid
            color: Theme.fade(Theme.background, 0.8)
        }
    }

    MenuList {
        id: menu
        focus: true
        y: Theme.bladed ? 380 : Theme.panes ? page.offersTop : 0
        width: page.listWidth
        height: Theme.panes ? parent.height - y : Math.min(implicitHeight, parent.height * 0.5)
        items: page.offers.map(o => ({
            text: page.storeName(o.store),
            detail: page.price(o), about: page.how(o), tells: true
        }))
    }
    // Still asking the other stores: an empty row where their offers will
    // go and empty lines where the summary will be (no pop-in).
    Column {
        anchors { top: menu.bottom; topMargin: 6; left: menu.left }
        width: page.listWidth
        spacing: 6
        visible: page.info === null && !Theme.panes
        Placeholder { width: parent.width; height: 84 }
        Item { width: 1; height: 28 }
        Repeater {
            model: 3
            Placeholder { x: 28; width: (parent.width - 56) * (index === 2 ? 0.6 : 1); height: 22; shape: "line" }
        }
    }
    Rectangle {   // Blades: its cover, in a frame of light
        visible: Theme.bladed
        width: 236; height: 340
        radius: Theme.radius
        color: Qt.rgba(1, 1, 1, 0.5)
        border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.45)
        GameArt { anchors { fill: parent; margins: 9 } art: page.full.art || ({}); title: page.game.title || "" }
    }
    QrBox {
        id: code
        visible: Theme.panes && !!page.selected
        x: 1012
        link: page.selected ? page.selected.url : ""
        reach: Theme.bladed || !Ui.liquidStage ? 0 : Ui.liquidStage.width - 480 - x + 20
    }
    // Hard-edged: what it is, then its facts, a line each, beside the code; the
    // stores under them, always in the same place. A taller screen gives the
    // words its extra height.
    readonly property bool told: Theme.panes && !Theme.bladed
    readonly property real offersTop: 400 + Math.max(0, Math.min(160, height - 876))
    Column {
        id: words
        visible: page.told
        x: 24
        width: 900
        spacing: 24
        readonly property int lines: Math.max(2, Math.floor((page.offersTop - 40 - (facts.visible ? facts.height + spacing : 0)) / 32))
        Text {
            width: parent.width
            visible: page.asked && text !== ""
            text: Format.unescaped(page.full.summary || "").replace(/\s+/g, " ").trim()
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: 32
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WordWrap
            maximumLineCount: words.lines
            elide: Text.ElideRight
        }
        Facts { id: facts; width: parent.width; visible: page.asked && shown.length > 0; items: Format.storeFacts(page.full) }
        // Lines where they will be, until the store answers.
        Column {
            visible: !page.asked
            width: parent.width
            Repeater {
                model: 3
                Item { width: parent.width; height: 32; Placeholder { shape: "line"; anchors.verticalCenter: parent.verticalCenter; width: parent.width * (index === 2 ? 0.6 : 1); height: 16 } }
            }
        }
        Column {
            visible: !page.asked
            width: parent.width
            spacing: 12
            Repeater {
                model: 4
                Row {
                    height: 32
                    spacing: 18
                    Placeholder { shape: "line"; anchors.verticalCenter: parent.verticalCenter; width: 28; height: 28 }
                    Placeholder { shape: "line"; anchors.verticalCenter: parent.verticalCenter; width: 220 + 40 * (index % 3); height: 16 }
                }
            }
        }
    }
    Placeholder { visible: page.told && !page.asked && !code.visible; shape: "card"; x: code.x; width: code.width; height: code.height }
    Placeholder { visible: page.told && !page.asked && !page.offers.length; y: page.offersTop; width: page.listWidth; height: 71 }
    Backing { quiet: true; target: summary; padding: Theme.inset; targetHeight: Math.min(summary.height, summary.contentHeight) }
    Text {
        id: summary
        x: Theme.bladed ? 268 : Theme.panes ? 24 : Theme.inset
        y: Theme.panes ? 0 : menu.y + menu.height + 24 + Theme.inset
        width: Theme.bladed ? 700 : Theme.panes ? 900 : page.listWidth - 2 * x
        height: Theme.panes ? 332 : parent.height - y - Theme.inset
        visible: page.info !== null && !page.told
        // Whole sentences that fit, never cut mid-word (F22).
        text: [Format.sentences(Format.unescaped(page.full.summary || ""), 420),
               (page.full.genres || []).slice(0, 2).concat([page.full.developer, page.full.released]).filter(x => x).join(", ")].filter(x => x).join("\n\n")
        textFormat: Text.PlainText
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
        lineHeight: Theme.panes ? 1 : 1.15
        wrapMode: Text.WordWrap
        clip: true
    }
}
