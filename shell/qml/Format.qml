pragma Singleton
import QtQuick

// How things are said: store names, sizes, durations, dates. Nothing here is
// about the look (that is Theme), so themes never need to touch it.
QtObject {
    readonly property var region: Qt.locale(Regional.format)

    function number(value, decimals = 0, locale = region) {
        return Number(value).toLocaleString(locale, "f", decimals)
    }
    function date(value, style = Locale.ShortFormat, locale = region) {
        return value.toLocaleDateString(locale, style)
    }
    // Until just after the next minute turns. A clock asks each time: a minute
    // timer may be seconds out, and the error would stay.
    function toNextMinute() { return 60050 - Date.now() % 60000 }
    function time(value, locale = region) {
        return value.toLocaleTimeString(locale, Locale.ShortFormat)
    }
    // Hardware temperatures (processor, graphics, power board, fans) are
    // always in °C, whatever the region (OBS-11): that is how every tool,
    // datasheet and throttle limit states them. Only the digits follow the
    // locale.
    function temperature(celsius, locale = region) {
        return qsTr("%1 °C").arg(number(celsius, 0, locale))
    }
    function providerName(id) {
        return ({ steam: "Steam", epic: "Epic Games", gog: "GOG", xodus: "Xbox / Game Pass",
                  flatpak: "Flatpak", ports: "PC Ports", emulation: "This console", romm: "RomM",
                  kyty_ps5: "PS5 (Native)", battlenet: qsTr("Battle.net"), ea: qsTr("EA app"),
                  ubisoft: qsTr("Ubisoft Connect"), discord: "Discord", fluxer: "Fluxer",
                  local: qsTr("Your games") })[id] || id
    }
    // What the console's battery is doing (handheld.status's battery): the
    // time to full only while it charges, the time left only while it runs
    // down. On the charger but held short of full, it is just plugged in.
    function batteryLine(b) {
        const mins = b.minutesRemaining
        const time = !(mins > 0) ? "" : mins < 60 ? qsTr("%1m").arg(number(mins))
                   : qsTr("%1h %2m").arg(number(Math.floor(mins / 60))).arg(number(mins % 60))
        if (b.charging) return time ? qsTr("%1 to full").arg(time) : qsTr("Charging")
        if (String(b.status || "").toLowerCase() === "discharging") return time ? qsTr("%1 left").arg(time) : ""
        return b.plugged ? qsTr("Plugged in") : ""
    }
    // A few short facts on one line of text, told apart by space alone (Facts
    // is the same as an item, each fact kept whole). Three at most.
    function spaced(list) {
        return list.filter(x => !!x).slice(0, 3).join("\u00a0\u00a0\u00a0 ")
    }
    // Where a game comes from, as the player thinks of it.
    function sourceName(game) {
        if (game && game.partnerLauncher)
            return qsTr("Xbox / Game Pass, %1").arg(providerName(game.partnerLauncher))
        if (game && game.gamePass && game.provider !== "xodus")
            return qsTr("%1, Xbox / Game Pass").arg(providerName(game.provider))
        return (game && game.source) || providerName((game && game.provider) || "")
    }
    // Stores whose games need the publisher's own client or licence check
    // first: half a minute or more from Play to the game (measured for EA
    // and Ubisoft, docs/perf-launch-2026-12-23.md).
    readonly property var slowStores: ["ea", "ubisoft", "battlenet"]
    // Said before installing and while starting; "" for any other game.
    function slowStart(game) {
        const id = (game && (game.partnerLauncher || game.provider)) || ""
        return slowStores.includes(id)
            ? qsTr("%1 games often take 30 seconds to a minute or more to start.").arg(providerName(id)) : ""
    }
    // Text cut to whole sentences (F22): as many as fit in `max` characters,
    // ending at a full stop, never mid-word. With no sentence end in reach,
    // the first sentence whole.
    function sentences(text, max) {
        const t = (text || "").replace(/\s+/g, " ").trim()
        if (t.length <= max) return t
        const re = /[.!?…]["')\]]?(?=\s|$)/g
        let end = -1, m
        while ((m = re.exec(t)) !== null) {
            const at = m.index + m[0].length
            if (at > max) { if (end < 0) end = at; break }
            end = at
        }
        return end > 0 ? t.slice(0, end) : t
    }
    // What there is to know about a game at a glance, as [label, value]
    // pairs: both layouts' Home show these (Blades beside its list, Liquid
    // between the title and the cards), so they never disagree.
    function gameFacts(g) {
        const out = []
        if (!g) return out
        if (g.lastPlayed) out.push([qsTr("Last played"), ago(g.lastPlayed)])
        if (g.playtime >= 60) out.push([qsTr("Play time"), duration(g.playtime)])
        if ((g.genres || []).length) out.push([qsTr("Genre"), g.genres.slice(0, 3).join(", ")])
        if ((g.modes || []).length) out.push([qsTr("Players"), g.modes.slice(0, 3).join(", ")])
        if (g.developer || g.year)
            out.push([qsTr("Developer"), [g.developer, g.year ? String(g.year) : ""].filter(x => x).join(", ")])
        return out
    }
    // The Mudos release the console runs (system.info's version, updates.status's
    // installed): its name, or a build's commit; "" where there is none.
    function release(v) { return !v ? "" : v.tag || (v.commit || "").slice(0, 7) }
    function games(n) { return n === 1 ? qsTr("1 game") : qsTr("%1 games").arg(number(n)) }
    function bytes(n) {
        if (!n || n <= 0) return ""
        const units = ["B", "KB", "MB", "GB", "TB"]
        let i = 0
        while (n >= 1024 && i < units.length - 1) { n /= 1024; i++ }
        return number(n, n >= 10 || i === 0 ? 0 : 1) + " " + units[i]
    }
    function duration(seconds) {
        if (!seconds || seconds < 60) return ""
        const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60)
        if (h > 0 && m === 0) return qsTr("%1 h").arg(number(h))
        return h > 0 ? qsTr("%1 h %2 min").arg(number(h)).arg(number(m)) : qsTr("%1 min").arg(number(m))
    }
    // How long a download still needs, roughly; "" while that is not known.
    function timeLeft(job) {
        if (!job || job.state !== "running" || !(job.rate > 0) || !(job.total > job.downloaded)) return ""
        const minutes = Math.ceil((job.total - job.downloaded) / job.rate / 60)
        return minutes <= 1 ? qsTr("Less than a minute left") : qsTr("About %1 left").arg(duration(minutes * 60))
    }
    // Lower case: it always follows "Played".
    function ago(epoch) {
        if (!epoch) return ""
        const s = Date.now() / 1000 - epoch
        if (s < 3600) return qsTr("just now")
        if (s < 86400) return qsTr("%1 h ago").arg(number(Math.floor(s / 3600)))
        if (s < 86400 * 2) return qsTr("yesterday")
        if (s < 86400 * 30) return qsTr("%1 days ago").arg(number(Math.floor(s / 86400)))
        return date(new Date(epoch * 1000))
    }
}
