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
        return ({ steam: "Steam", epic: "Epic Games", gog: "GOG", itchio: "itch.io", amazon: "Amazon Games", android: "Android", openbnet: "OpenBNet (preview)", xodus: "Xbox / Game Pass",
                  flatpak: "Flathub", ports: "PC Ports", emulation: "This console", romm: "RomM",
                  kyty_ps5: "PS5 (Native)", battlenet: qsTr("Battle.net"), ea: qsTr("EA app"),
                  ubisoft: qsTr("Ubisoft Connect"), discord: "Discord", fluxer: "Fluxer",
                  local: qsTr("Manually Installed") })[id] || id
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
    // A value and its unit's note on one line, in a menu row's narrow detail.
    // Facts about a thing are not joined: each has its own line (Facts).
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
    // The game itself, among the versions of it: "PC (via Steam)", "PS2 (via PCSX2)".
    function originalName(g) {
        if (!g || !g.id) return ""
        const emulated = g.provider === "romm" || g.provider === "emulation"
        const on = emulated ? g.system || madeFor(g) : qsTr("PC"), via = emulated ? g.emulator || "" : g.provider === "local" ? "" : providerName(g.partnerLauncher || g.provider)
        return via ? qsTr("%1 (via %2)").arg(on).arg(via) : on
    }
    // One of its store's builds, by what it runs as: "linux" or "windows".
    function buildName(g, build) {
        const name = build === "linux" ? qsTr("Linux version") : qsTr("Windows version")
        return g && g.provider ? qsTr("%1 (via %2)").arg(name).arg(providerName(g.provider)) : name
    }
    // The one that tells most, where a row has room for one: a console game's
    // system, else its first store.
    function madeFor(game) {
        const parts = sourceName(game).split(", ")
        return game && (game.provider === "romm" || game.provider === "emulation") && parts.length > 1 ? parts.slice(1).join(", ") : parts[0]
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
    // A store's text with the web's own spellings of characters ("&amp;") put
    // right, once: the text is then shown as it is, never as HTML.
    readonly property var entities: ({ amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'", nbsp: " ", ndash: "\u2013", mdash: "\u2014", hellip: "\u2026",
                                       lsquo: "\u2018", rsquo: "\u2019", ldquo: "\u201c", rdquo: "\u201d", trade: "\u2122", reg: "\u00ae", copy: "\u00a9", bull: "\u2022" })
    function unescaped(text) {
        return (text || "").replace(/&(?:#(\d{1,7})|#x([0-9a-f]{1,6})|([a-z]{2,8}));/gi, (whole, dec, hex, name) => {
            if (name) return entities[name.toLowerCase()] || whole
            const code = dec ? parseInt(dec) : parseInt(hex, 16)
            return code > 31 && code < 0x110000 ? String.fromCodePoint(code) : whole
        })
    }
    // What a store tells of a game it sells, a fact a line.
    function storeFacts(g) {
        if (!g) return []
        return (g.genres || []).slice(0, 3).map(x => ({ icon: "tag", text: x }))
            .concat([{ icon: "tools", text: g.developer || "" }, { icon: "calendar", text: g.released || "" }]).filter(f => f.text)
    }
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
    // What there is to know about a game, one fact an entry, most telling
    // first: [{ key, icon, text, tone? }], shown by Facts, each on its own
    // line behind its glyph. Every page and layout takes them from here, so
    // they never disagree. `leave`: keys not wanted, where the page says
    // them another way.
    readonly property var modeIcons: ({ "Single player": "user", "Split screen": "split", "Online (MMO)": "globe" })
    function facts(g, leave) {
        if (!g || !g.id) return []
        const out = [], add = (key, icon, text, tone) => { if (text && !(leave || []).includes(key)) out.push({ key: key, icon: icon, text: text, tone: tone || "" }) }
        const emulated = g.provider === "romm" || g.provider === "emulation"
        // "RomM, PlayStation 2" and "Xbox / Game Pass, EA app" are two facts each.
        const from = sourceName(g).split(", "), system = emulated && from.length > 1 ? from.slice(1).join(", ") : ""
        if (system) add("source", "gamepad", system)
        else for (const s of from) add("source", emulated ? "gamepad" : "bag", s)
        if (g.lastPlayed) add("played", "clock", qsTr("Played %1").arg(ago(g.lastPlayed)))
        if (g.playtime >= 60) add("time", "hourglass", qsTr("%1 in all").arg(duration(g.playtime)))
        if (g.installed) add("size", "disk", bytes(g.installSize))
        else add("size", "download", g.downloadSize || g.installSize ? qsTr("%1 to download").arg(bytes(g.downloadSize || g.installSize)) : "")
        const c = g.compat && g.compat.label ? g.compat : null, tone = c ? c.plainTone || c.tone || "" : ""
        if (g.unsupported) add("runs", "warning", qsTr("Cannot run on this console"), "bad")
        else if (c) add("runs", tone === "bad" || tone === "warn" ? "warning" : "check", c.plain || c.label, tone === "good" ? "" : tone)
        if (g.rating) add("rating", "star", qsTr("Rated %1").arg(number(g.rating)))
        if (system) add("store", "cloud", from[0])
        for (const m of (g.modes || []).slice(0, 4)) add("mode", modeIcons[m] || "people", m)
        for (const x of (g.genres || []).slice(0, 2)) add("genre", "tag", x)
        if (g.year) add("year", "calendar", String(g.year))
        add("developer", "tools", g.developer || "")
        return out
    }
    // What a game's page and Home say of it, five lines at most: where it is
    // from, when it was played, how it runs, how many can play, its genres.
    // `whole`: a game's own page, where never played is said too.
    function gameFacts(g, whole) {
        if (!g || !g.id) return []
        const emulated = g.provider === "romm" || g.provider === "emulation"
        const c = g.compat && g.compat.label ? g.compat : null, tone = c ? c.plainTone || c.tone || "" : ""
        const inAll = g.playtime >= 60 ? qsTr("%1 in all").arg(duration(g.playtime)) : ""
        const together = list => { const t = (list || []).join(", "); return t ? t[0] + t.slice(1).toLowerCase() : "" }
        const from = sourceName(g).split(", ")
        return [
            { key: "source", icon: emulated ? "gamepad" : "source", text: emulated && from.length > 1 ? from.slice(1).join(", ") : from.join(", ") },
            { key: "played", icon: "clock", text: !g.lastPlayed ? inAll || (whole && g.installed ? qsTr("Not played yet") : "") : inAll ? qsTr("Played %1, %2").arg(ago(g.lastPlayed)).arg(inAll) : qsTr("Played %1").arg(ago(g.lastPlayed)) },
            g.unsupported ? { key: "runs", icon: "warning", text: qsTr("Cannot run on this console"), tone: "bad" }
                          : { key: "runs", icon: tone === "bad" || tone === "warn" ? "warning" : "check", text: c ? c.plain || c.label : "", tone: tone === "good" ? "" : tone },
            { key: "mode", icon: (g.modes || []).length > 1 ? "people" : modeIcons[(g.modes || [])[0]] || "user", text: together(g.modes) },
            { key: "genre", icon: "tag", text: together((g.genres || []).slice(0, 3)) },
        ].filter(f => f.text).map(f => Object.assign({ tone: "" }, f))
    }
    // What each store asks for it, a fact a line.
    function offerFacts(g) {
        if (!g) return []
        if (g.port) return [{ icon: "sparkle", text: g.port.designation || qsTr("Native version") }]
        return (g.offers || []).slice(0, 6).map(o => ({ icon: o.free ? "sparkle" : "bag", text: [providerName(o.store), o.price].filter(x => x).join(": ") }))
            .concat((g.owned || []).length ? [{ icon: "check", text: qsTr("Already yours") }] : [])
    }
    // The strip on a Store card: what is different about it, and its price.
    function offerTag(g) {
        if (!g) return { tag: "", price: "", deal: false }
        if (g.port) return { tag: g.port.installed ? qsTr("Installed") : g.port.designation || "", price: "", deal: false }
        const o = g.offers || [], best = o.find(x => x.store === g.best) || o[0] || {}
        if (g.installed) return { tag: qsTr("Installed"), price: "", deal: false }
        if ((g.owned || []).length) return { tag: qsTr("Owned"), price: "", deal: false }
        return { tag: g.discount > 0 && !best.free ? "\u2212" + number(g.discount) + "%" : "", price: best.price || "", deal: true }
    }
    // Home's: how the game stands (paused, new here), then its facts. `entry`
    // is HomeFeed's.
    function homeFacts(entry, paused) {
        const g = entry ? entry.game : null
        if (!g) return []
        const now = paused ? { icon: "pause", text: qsTr("Paused") }
                  : !g.installed ? { icon: "download", text: qsTr("Owned") }
                  : entry.badge === "Installed" ? { icon: "sparkle", text: qsTr("Recently installed") } : null
        return (now ? [Object.assign({ key: "now", tone: "" }, now)] : []).concat(gameFacts(g)).slice(0, 5)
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
