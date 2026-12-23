import QtQuick
import Mudos

// A game in the store: every store that sells it, with its price. The
// selected store's page is a QR code: buying happens on the phone, where the
// player is already signed in. Nothing here signs in to a store.
SubPage {
    id: page
    property var game: ({})          // what the shelf knew: title, offers, art
    property var info: null          // the full page from the daemon
    readonly property var full: info || game
    readonly property var offers: full.offers || []
    readonly property var owned: full.owned || []
    readonly property var selected: offers[menu.currentIndex] || null
    title: game.title || "Store"
    hints: [{ button: "b", text: "Back" }]

    readonly property var storeNames: ({ steam: "Steam", epic: "Epic Games Store", gog: "GOG" })
    function storeName(id) { return storeNames[id] || Format.providerName(id) }
    function date(iso) { return iso ? Format.date(new Date(iso)) : "" }

    function subtitle(o) {
        if (owned.indexOf(o.store) >= 0) return "In your library"
        if (o.freeToKeep) return "Free to keep until " + date(o.until)
        if (full.freeFrom && o.store === "epic") return "Free to keep from " + date(full.freeFrom)
        const lowest = o.store === full.best && offers.filter(x => x.cents >= 0).length > 1 ? "Lowest price" : ""
        if (o.discount > 0) return (lowest ? lowest + " ·\u00a0" : "") + "was " + o.original + ", −" + o.discount + "%"
            + (o.until ? " until " + date(o.until) : "")
        if (o.cents < 0) return "Price on the store's page"
        return lowest
    }

    aside: selected ? {
        title: (owned.indexOf(selected.store) >= 0 ? "On " : "Buy on ") + storeName(selected.store),
        about: owned.indexOf(selected.store) >= 0
            ? "You already own this on " + storeName(selected.store) + "."
            : selected.cents < 0 ? "Scan to see the price and buy on your phone."
            : selected.free ? "Scan to claim it on your phone. It joins your library here once it's yours."
            : "Scan to buy it on your phone. It joins your library here once it's yours.",
        facts: [{ label: "Price", value: selected.cents < 0 ? "See store" : selected.price,
                  tone: selected.free || selected.discount > 0 ? "good" : "" }]
               .concat(full.developer ? [{ label: "Developer", value: full.developer }] : [])
               .concat(full.released ? [{ label: "Released", value: full.released }] : [])
               .concat((full.genres || []).length ? [{ label: "Genre", value: full.genres.slice(0, 2).join(", ") }] : []),
        qr: selected.url,
        qrCaption: "Point your phone's camera here to open " + storeName(selected.store) + "."
    } : null
    asideMinHeight: 640

    Component.onCompleted: Backend.call("store.game", { title: game.title, offers: game.offers || [], art: game.art || {} },
                                        (r, err) => { if (!err) page.info = r })

    // The hero art, faint behind everything. Under Liquid it is whole and
    // shaded instead of see-through, and the page's glass refracts it (PageArt).
    PageArt {
        id: pageArt
        owner: page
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
        width: page.listWidth
        height: Math.min(implicitHeight, parent.height * 0.5)
        rowHeight: 104
        items: page.offers.map(o => ({
            text: page.storeName(o.store),
            subtitle: page.subtitle(o),
            detail: page.owned.indexOf(o.store) >= 0 ? "Owned" : o.cents < 0 ? "" : o.price,
            action: () => page.shell.toast("Scan the code with your phone to " + (o.free ? "claim" : "buy") + " it on "
                                           + page.storeName(o.store), "")
        }))
    }
    // Still asking the other stores: an empty row where their offers will
    // go and empty lines where the summary will be (no pop-in).
    Column {
        anchors { top: menu.bottom; topMargin: 6; left: menu.left }
        width: page.listWidth
        spacing: 6
        visible: page.info === null
        Placeholder { width: parent.width; height: 84 }
        Item { width: 1; height: 28 }
        Repeater {
            model: 3
            Placeholder { x: 28; width: (parent.width - 56) * (index === 2 ? 0.6 : 1); height: 22; shape: "line" }
        }
    }
    Backing { target: summary; padding: 24; targetHeight: Math.min(summary.height, summary.contentHeight) }
    Text {
        id: summary
        anchors { top: menu.bottom; topMargin: 40; left: menu.left; leftMargin: 28 }
        width: page.listWidth - 56
        height: parent.height - y
        visible: page.info !== null
        // Whole sentences that fit, never cut mid-word (F22).
        text: Format.sentences(page.full.summary || "", 420)
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        lineHeight: 1.15
        wrapMode: Text.WordWrap
        clip: true
    }
}
