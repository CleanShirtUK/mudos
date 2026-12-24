import QtQuick
import Mudos

// Time zone (B23): the regions, then the places in one, each with its offset
// now. From setup (onChosen carries setup on) and System › Time zone.
SubPage {
    id: page
    title: "Time zone"
    property var info: ({ zones: [] })
    property string region: ""
    property var onChosen: null
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    Component.onCompleted: Backend.call("system.timezone", {}, (r, e) => { if (!e && r) page.info = r })
    readonly property var zones: info.zones || []
    readonly property var regions: zones.map(z => z.region).filter((r, i, all) => all.indexOf(r) === i)
    function zone(id) { return zones.find(z => z.id === id) || null }
    readonly property var current: zone(info.zone || "")
    readonly property var suggested: info.suggested && info.suggested !== info.zone ? zone(info.suggested) : null
    function label(z) { return z ? (z.region === "Other" ? z.city : z.city + ", " + z.region) : "" }

    onBack: function() {
        if (!page.region) return false
        const was = page.region
        page.region = ""
        Qt.callLater(() => list.currentIndex = page.regions.indexOf(was) + (page.suggested ? 1 : 0))
        return true
    }

    function choose(id) {
        Busy.run("timezone", qsTr("Setting the time zone…"), "system.setTimezone", { zone: id }, () => {
            page.shell.toast("Time zone set: " + page.label(page.zone(id)), "good")
            const next = page.onChosen
            page.shell.pop(page)
            if (next) next(id)
        }, { about: id })
    }

    aside: ({
        title: "Time zone",
        about: "Sets the console's clock: the time on Home, in saves and in games. "
             + "Choose the place nearest you in the same zone.",
        facts: [
            { label: "Now", value: page.current ? page.label(page.current) + " (" + page.current.offset + ")" : "Not set (UTC)",
              tone: page.info.chosen ? "good" : "" },
            { label: "Suggested", value: page.suggested ? page.label(page.suggested) : "—" },
        ],
        note: "Change it any time in System › Time zone." })

    MenuList {
        id: list
        width: page.listWidth
        height: parent.height
        focus: true
        items: page.region
            ? page.zones.filter(z => z.region === page.region).map(z => ({
                  text: z.city, detail: z.id === page.info.zone ? z.offset + "  ✓" : z.offset,
                  busy: Busy.about("timezone") === z.id ? Busy.text("timezone") : "",
                  action: () => page.choose(z.id) }))
            : (page.suggested ? [{ text: "Use " + page.label(page.suggested), detail: "Suggested", busy: Busy.text("timezone"),
                                   action: () => page.choose(page.suggested.id) }] : [])
              .concat(page.regions.map(r => ({
                  text: r, detail: page.current && page.current.region === r ? page.current.city : "",
                  action: () => { page.region = r
                                  const at = page.zones.filter(z => z.region === r).findIndex(z => z.id === page.info.zone)
                                  Qt.callLater(() => list.currentIndex = Math.max(0, at)) } })))
    }
}
