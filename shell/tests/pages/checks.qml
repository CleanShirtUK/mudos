import QtQuick
import QtQuick.Controls
import QtTest
import Mudos

// The shell's real pages, off screen: a test answers what they ask, in the
// order it likes. daemon/tests/test_shell_pages.py puts the module together.
Item {
    id: root
    width: 1920; height: 1080      // the console's stage, on every screen (Main.qml scales it)
    readonly property Item shellItem: shell

    // What pages use of Main.qml.
    Item {
        id: shell
        anchors.fill: parent
        property var said: []
        property bool canSuspend: true
        property var idle: null
        property string browserUrl: ""
        property string runningId: ""
        property var runningGame: ({})
        property var perfOverlay: ({ installed: true, level: 0, game: 0 })
        property var display: ({ rates: [], refreshHz: 0 })
        property var emulatorRows: []
        function toast(text, kind) { said = said.concat([text]) }
        function notice(title, text) { said = said.concat([title]) }
        function push(file, props) { return stack.push(file, props || {}) }
        function pop(expected) { if (stack.depth > 1 && (!expected || stack.currentItem === expected)) stack.pop() }
        function focusContent() {}
        function perfLevelName(level) { return String(level) }
        function perfChoice(current, pick) { return { current: current, options: [{ value: 0, text: "Off" }, { value: 1, text: "FPS" }], pick: pick } }
        function frameGenActive(fg) { return !!(fg && fg.running && fg.running.active) }
        function jobFor() { return null }
        StackView { id: stack; anchors.fill: parent }
    }
    Component { id: plain; Item {} }

    TestCase {
        id: test
        name: "Pages"
        when: windowShown

        function init() {
            Backend.calls = []
            Backend.providers = []
            Backend.connected = true
            Busy.active = {}
            shell.said = []
            stack.clear(StackView.Immediate)
            stack.push(plain, StackView.Immediate)
        }
        function open(file, props) {
            const before = stack.depth
            const page = stack.push(Qt.resolvedUrl(file), Object.assign({ shell: shell }, props || {}), StackView.Immediate)
            compare(stack.depth, before + 1, file)      // it loaded
            return page
        }
        function asked(method) { return Backend.asked(method) }
        function answer(method, result, error, which) {
            const all = asked(method)
            verify(all.length, method + " was not asked")
            all[which === undefined ? all.length - 1 : which].answer(result, error || "")
        }

        // ---- the web browser --------------------------------------------------
        function test_the_browser_opens_on_its_list_and_b_leads_back_to_it() {
            shell.browserUrl = ""
            const page = open("BrowserPage.qml")
            answer("web.status", { bookmarks: [{ url: "https://a.example/", title: "A" }], forget: [] })
            const row = key => page.rows.find(r => r.key === key)
            verify(page.listing && !page.onPage)
            verify(!row("page") && !row("reload"))      // no page yet
            row("b:https://a.example/").action()
            verify(!page.listing)
            compare(shell.browserUrl, "https://a.example/")
            page.onBack()                               // nothing behind it: the drawer, over the page
            const list = listIn(page)
            verify(page.listing && list && list.visible && row("page") && row("reload"))
            row("mark").action()
            compare(asked("web.setBookmark")[0].params.on, false)
            answer("web.setBookmark", { bookmarks: [], forget: [] })
            verify(!page.rows.some(r => r.bookmark))
            page.onBack()                               // out
            compare(stack.depth, 1)
            compare(shell.browserUrl, "")
        }
        function test_a_browser_left_by_guide_opens_where_it_was() {
            shell.browserUrl = "https://b.example/guide"
            const page = open("BrowserPage.qml")
            verify(!page.listing)
            compare(page.address, "https://b.example/guide")
            shell.browserUrl = ""
        }

        // ---- recovery ---------------------------------------------------------
        Component { id: recoveryMenu; RecoveryMenu {} }
        function test_a_half_erased_console_is_not_gone_on_with() {
            const goOn = ["Continue to the console", "Start the console", "Start an earlier version"]
            for (const installer of [false, true]) for (const standalone of [false, true]) {
                Boot.hasInstaller = installer
                Boot.standalone = standalone
                for (const reason of ["erase", "requested"]) {
                    Boot.reason = reason
                    const menu = createTemporaryObject(recoveryMenu, root)
                    const texts = menu.mainPage().items.map(i => i.text)
                    compare(texts.filter(t => goOn.includes(t)).length, reason === "erase" ? 0 : 2, texts)
                    compare(texts.filter(t => t === "Erase everything").length, reason === "erase" || !installer ? 1 : 0, texts)
                    compare(texts.includes("Reinstall Mudos"), installer)
                }
            }
            Boot.hasInstaller = Boot.standalone = false
            Boot.reason = ""
        }

        function find(item, wanted) {
            if (wanted(item)) return item
            for (const c of item.children) { const f = find(c, wanted); if (f) return f }
            return null
        }
        function test_the_recovery_list_shows_that_it_goes_on() {
            const menu = createTemporaryObject(recoveryMenu, root)
            const arrow = find(menu, i => i.drop !== undefined && !!i.view)
            verify(arrow)
            const list = arrow.view
            tryVerify(() => list.contentHeight > list.height)
            verify(arrow.visible)
            list.positionViewAtEnd()
            tryCompare(arrow, "visible", false)
        }

        // ---- signing in -------------------------------------------------------
        function steam(signedIn) {
            return [{ id: "steam", name: "Steam", account: signedIn ? { name: "Player" } : null, client: { signedIn: false, qr: true } }]
        }
        function firstCode() {
            Backend.providers = steam(false)
            const page = open("SignInPage.qml", { provider: Backend.providers[0] })
            answer("library.signIn", { method: "qr", url: "https://example.org/1", message: "Scan" })
            return page
        }
        function test_steam_goes_on_to_the_second_code() {
            const page = firstCode()
            Backend.providers = steam(true)
            compare(page.part, "client")
            compare(asked("library.clientSignInQr").length, 1)
        }
        function test_steam_approved_after_back_asks_for_no_second_code() {
            const page = firstCode()
            stack.pop()                       // leaves with its animation
            verify(stack.busy)
            Backend.providers = steam(true)
            compare(asked("library.clientSignInQr").length, 0)
            compare(shell.said.length, 1)     // it did sign in
            tryCompare(stack, "busy", false)
            compare(asked("library.cancelSignIn").length, 0)
        }
        function test_steam_approved_while_another_page_is_on_top() {
            const page = firstCode()
            stack.push(plain, StackView.Immediate)
            Backend.providers = steam(true)
            compare(asked("library.clientSignInQr").length, 1)
        }
        function test_discord_shows_only_its_own_attempt() {
            const page = open("DiscordSignInPage.qml", { network: { state: "signedOut" } })
            Backend.notification("signin.failed", { provider: "discord", message: "The code expired." })   // an earlier one's
            compare(page.error, "")
            answer("social.signIn", { url: "https://example.org", code: "ABCD" })
            compare(page.code, "ABCD")
            Backend.notification("signin.failed", { provider: "discord", message: "The code expired." })
            compare(page.error, "The code expired.")
        }

        // ---- erasing a drive --------------------------------------------------
        function drive(more) {
            return Object.assign({ id: "d", name: "Stick", devName: "mudostest0", total: 1000, needsFormat: true, contents: [] }, more)
        }
        function test_erase_needs_the_services_mark() {
            const page = open("StoragePage.qml")
            answer("storage.list", { drives: [drive({ formatId: "S1#4" })], defaultId: "" })
            // Hard-edged, a drive is a row and what can be done with it is under it.
            const erase = () => Theme.panes ? page.menuItems.find(r => r.key === "drive:d").rows[0] : page.menuItems[0]
            verify(erase().enabled !== false)
            verify(page.same(page.drives[0], drive({ formatId: "S1#4" })))
            for (const none of [{}, { formatId: "" }, { formatId: null }]) {
                page.drives = [drive(none)]
                compare(erase().enabled, false)
                verify(erase().subtitle)
                verify(!page.same(page.drives[0], drive(none)))
            }
        }

        function test_drives_with_games_stand_side_by_side() {
            if (!Theme.panes) return
            const page = open("StoragePage.qml")
            const has = (id, name) => drive({ id: id, name: name, needsFormat: false, ready: true, mounted: true, free: 400 })
            let games = null
            find(page, i => { games = games || Array.from(i.data).find(r => r && r.installedOnly === true && r.append); return !!games })
            for (const id of ["internal", "sd"]) games.append({ id: "steam:" + id, title: id, storageId: id, installSize: 5, provider: "steam", installed: true })
            answer("storage.list", { drives: [has("internal", "Inside"), has("sd", "Card")], defaultId: "internal" })
            const shelf = () => page.menuItems.find(r => r.key === "drives")
            compare(shelf().cells.map(c => c.text), ["Inside", "Card"])
            const list = menu(page)
            wait(20)                            // (it goes to the top once it has loaded)
            list.currentIndex = page.menuItems.indexOf(shelf())
            list.forceActiveFocus()
            keyClick(Qt.Key_Right)
            compare(shelf().at, 1)
            tryCompare(list, "currentIndex", page.menuItems.indexOf(shelf()))   // the rows are new: still on this one
            keyClick(Qt.Key_Right)              // the last one: stays
            compare(shelf().at, 1)
            keyClick(Qt.Key_Left)
            compare(shelf().at, 0)
        }

        // ---- a level set where it stands ---------------------------------------
        Component {
            id: levels
            MenuList {
                property int level: 50
                width: 900; height: 500
                items: [{ key: "level", text: "Level", value: String(level), edits: "a", adjust: d => level += d * 5 }, { key: "other", text: "Other", action: () => {} }]
            }
        }
        function test_a_level_is_changed_only_between_two_presses() {
            if (!Theme.panes) return
            const list = createTemporaryObject(levels, root)
            if (!list.tree) return
            list.forceActiveFocus()
            keyClick(Qt.Key_Right)
            compare(list.level, 50)
            keyClick(Qt.Key_Return)
            verify(list.setting)
            keyClick(Qt.Key_Right)
            keyClick(Qt.Key_Down)               // stays on it
            compare(list.currentIndex, 0)
            compare(list.level, 55)
            keyClick(Qt.Key_Return)
            verify(!list.setting)
            keyClick(Qt.Key_Left)
            compare(list.level, 55)
        }

        function test_a_stores_text_has_its_characters_put_right() {
            compare(Format.unescaped("Tom &amp; Jerry&#39;s &quot;best&quot; &#x2014; &lt;b&gt; &nope; &amp;lt;"), "Tom & Jerry's \"best\" \u2014 <b> &nope; &lt;")
            compare(Format.unescaped(undefined), "")
        }

        function test_a_controller_has_the_name_it_was_paired_by() {
            const page = open("ControllersPage.qml")
            answer("system.bluetoothStatus", { available: true, powered: true, devices: [{ address: "F4:00:00:00:00:01", name: "Xbox Wireless Controller", connected: true, paired: true },
                                                                                       { address: "F4:00:00:00:00:02", name: "Wireless Controller", connected: true, paired: true }] })
            compare(page.nameOf({ name: "Microsoft X-Box One pad", address: "F4:00:00:00:00:01" }), "Xbox Wireless Controller")
            compare(page.nameOf({ name: "DualShock 4", address: "F4:00:00:00:00:02" }), "DualShock 4")
            compare(page.nameOf({ name: "Generic Gamepad", address: "F4:00:00:00:00:02" }), "Wireless Controller")
            compare(page.nameOf({ name: "Steam Deck", address: "" }), "Steam Deck")
        }

        // ---- leftover files ----------------------------------------------------
        function storagePage() {
            const page = open("StoragePage.qml")
            answer("storage.list", { drives: [drive({ id: "internal", needsFormat: false, ready: true, mounted: true })], defaultId: "internal" })
            const item = page.menuItems.find(i => i.text === "Clean up leftover files")
            verify(item)
            item.action()
            return page
        }
        function test_leftovers_are_listed_before_they_go() {
            const page = storagePage()
            answer("storage.leftovers", { items: [{ id: "/g/xodus/A", kind: "game", name: "A", size: 100 },
                                                  { id: "/g/prefixes/epic-b", kind: "prefix", name: "B", size: 50 }], size: 150, kept: 1 })
            const dialog = find(page, i => typeof i.ask === "function")
            verify(dialog.visible)
            verify(dialog.body.includes("Windows files of B"))
            verify(dialog.body.includes("Those stay"))
            compare(asked("storage.cleanLeftovers").length, 0)
            dialog.onConfirm()
            compare(asked("storage.cleanLeftovers")[0].params.ids, ["/g/xodus/A", "/g/prefixes/epic-b"])
            answer("storage.cleanLeftovers", { removed: 2, freed: 150, left: 0 })
            compare(shell.said.length, 1)
        }
        function test_no_leftovers_asks_nothing() {
            const page = storagePage()
            answer("storage.leftovers", { items: [], size: 0, kept: 0 })
            compare(shell.said, ["Nothing to clean up"])
            verify(!find(page, i => typeof i.ask === "function").visible)
        }

        // ---- BC-250 graphics cores ------------------------------------------------
        function coresPage(cu) {
            const page = open("Bc250CoresPage.qml")
            answer("bc250.cuFactory", { cu: Object.assign({ mask: "0x1d,0x1f,0x0f,0x1f", factory: "0x1d,0x1f,0x0f,0x1f",
                                                           failed: "0x02,0x00,0x00,0x00", activeCus: 36 }, cu || {}) })
            return page
        }
        function test_cores_start_as_the_board_has_them_and_are_tested_as_chosen() {
            const page = coresPage()
            compare(page.count, 36)
            verify(!page.isOn(0, 1) && page.isOn(0, 2) && !page.isOn(2, 4))
            page.askTest()                              // nothing chosen: nothing to test
            compare(asked("bc250.cuUnlockTest").length, 0)
            page.row = 2; page.column = 4
            const grid = find(page, i => i.objectName === "cores")
            grid.forceActiveFocus()
            keyClick(Qt.Key_Return)
            compare(page.count, 38)
            keyClick(Qt.Key_F13)
            const dialog = find(page, i => typeof i.ask === "function")
            verify(dialog.visible)
            compare(asked("bc250.cuUnlockTest").length, 0)
            dialog.onConfirm()
            compare(asked("bc250.cuUnlockTest")[0].params.targetMask, "0x1d,0x1f,0x1f,0x1f")
        }
        function test_cores_that_failed_are_said_and_no_group_goes_empty() {
            const page = coresPage()
            page.toggle(0, 1)
            page.askTest()
            const dialog = find(page, i => typeof i.ask === "function")
            verify(dialog.danger)
            verify(dialog.body.includes("did not pass a test before"))
            dialog.close()
            for (let c = 0; c < 4; c++) page.toggle(2, c)
            compare(page.masks[2], 0x08)
            keyClick(Qt.Key_F14)
            compare(page.text(page.masks), "0x1d,0x1f,0x0f,0x1f")
        }
        function test_cores_not_read_offer_no_choice() {
            const page = coresPage({ mask: "", factory: "", activeCus: 24 })
            verify(!page.known)
            verify(!find(page, i => i.objectName === "cores").visible)
            compare(page.hints.length, 1)
        }

        // ---- first setup ------------------------------------------------------
        function lastStep() {
            const page = open("OnboardingPage.qml")
            page.step = page.ids.indexOf("ready")
            page.finish()
            verify(page.finishing)
            return page
        }
        function test_late_answers_leave_the_last_step_alone() {
            const page = lastStep()
            answer("seed.status", { pendingAccounts: true, accounts: [] })
            compare(page.at, "ready")
            answer("system.timezone", { zones: [{ id: "Europe/London", city: "London" }], zone: "UTC", chosen: false })
            compare(page.at, "ready")
        }
        function test_what_came_late_is_asked_again_if_setup_could_not_finish() {
            const page = lastStep()
            answer("seed.status", { pendingAccounts: true, accounts: [] })
            answer("system.finishOnboarding", null, "no")
            verify(!page.finishing)
            compare(asked("seed.status").length, 2)
            answer("seed.status", { pendingAccounts: true, accounts: [] })
            compare(page.at, "pin")
        }
        function test_library_setup_leaves_once_it_is_on_top_again() {
            const page = open("LibrarySetupPage.qml")
            stack.push(plain, StackView.Immediate)
            Backend.notification("library.setup", { state: "done" })
            wait(1800)
            compare(stack.depth, 3)
            stack.pop(StackView.Immediate)
            tryCompare(stack, "depth", 1, 4000)
        }

        // ---- the clock and the time zone --------------------------------------
        function menu(page) { return find(page, i => i.items !== undefined && i.currentIndex !== undefined) }
        readonly property var zones: [
            { id: "Africa/Accra", region: "Africa", city: "Accra", offset: "UTC+00:00" },
            { id: "Europe/Berlin", region: "Europe", city: "Berlin", offset: "UTC+01:00" },
            { id: "Europe/London", region: "Europe", city: "London", offset: "UTC+00:00" }]
        function test_time_zone_opens_on_the_one_in_use() {
            const page = open("TimeZonePage.qml")
            answer("system.timezone", { zones: zones, zone: "Europe/London", chosen: true, suggested: "" })
            tryVerify(() => menu(page).items[menu(page).currentIndex].text === "London")
            verify(page.onBack())
            tryVerify(() => menu(page).items[menu(page).currentIndex].text === "Europe")
            verify(!page.onBack())
        }
        function test_time_zone_in_setup_opens_on_the_regions() {
            const page = open("TimeZonePage.qml", { onChosen: () => {} })
            answer("system.timezone", { zones: zones, zone: "Europe/London", chosen: false, suggested: "" })
            compare(page.region, "")
        }
        Component { id: minuteClock; MinuteClock {} }
        function test_clock_follows_a_new_time_zone_at_once() {
            const clock = createTemporaryObject(minuteClock, root)
            const before = clock.now
            wait(20)
            Backend.notification("other", {})
            compare(clock.now, before)
            Backend.notification("system.timezoneChanged", { zone: "Europe/Berlin" })
            verify(clock.now > before)
        }

        // ---- the boot screen --------------------------------------------------
        Component { id: bootSplash; BootSplash {} }
        function test_boot_waits_only_for_stores_with_an_account() {
            const store = over => Object.assign({ id: "gog", name: "GOG", available: true, needsAccount: true,
                                                  settled: false, busy: true, account: null }, over)
            const splash = createTemporaryObject(bootSplash, root)
            Backend.providers = [store({}), store({ id: "epic", account: { name: "x", unverified: true } }),
                                 store({ id: "emulation", needsAccount: false })]
            compare(splash.busy.map(p => p.id).join(), "epic,emulation")
            Backend.providers = [store({})]
            compare(splash.busy.length, 0)
        }

        // ---- the version ------------------------------------------------------
        function test_about_and_updates_name_the_same_version() {
            const about = open("AboutPage.qml")
            answer("system.info", { version: { tag: "v2026.12.25-dev.10", commit: "4edbefae1" } })
            compare(about.facts[0].value, "v2026.12.25-dev.10")
            const updates = open("UpdatesPage.qml")
            compare(updates.version({ tag: "v2026.12.25-dev.10", commit: "4edbefae1" }), about.facts[0].value)
            compare(updates.version({ tag: "", commit: "4edbefae1" }), "4edbefa")
        }

        // ---- friends ----------------------------------------------------------
        function test_friends_that_could_not_be_read_are_said() {
            const page = open("SocialPage.qml")
            const view = find(page, i => i.openRow !== undefined)
            const gog = { id: "gog", state: "error", message: "GOG did not." }
            answer("social.overview", { networks: [gog, { id: "steam", state: "ready" }], friends: [], unread: 0, ready: true })
            compare(view.rows.map(r => r.network.id).join(), "gog")
            tryVerify(() => view.aside && view.aside.about === "GOG did not.")
            view.compact = true         // over a game: signed in, so not told to sign in
            shell.said = []
            view.openRow(view.rows[0])
            compare(shell.said.join(), "GOG did not.")
            view.openRow({ kind: "network", network: { id: "epic", state: "signedOut" } })
            verify(shell.said[1].startsWith("Sign in"))
            view.compact = false
            answer("social.overview", { networks: [gog], unread: 0, ready: true,
                                        friends: [{ key: "gog:1", id: "1", network: "gog", name: "A", state: "offline" }] })
            compare(view.rows.map(r => r.kind).join(), "friend")
        }

        // ---- controllers ------------------------------------------------------
        function test_an_older_search_refused_does_not_end_the_new_one() {
            const page = open("ControllersPage.qml")
            page.setPairing(true); page.setPairing(false); page.setPairing(true)
            const all = asked("system.bluetoothAutoPair")
            compare(all.length, 3)
            all[0].answer({ active: false }, "")
            verify(page.pairing)
            all[2].answer({ active: false, error: "Bluetooth is unavailable." }, "")
            verify(!page.pairing)
        }
        Component { id: noController; NoControllerOverlay { width: 1920; height: 1080; shell: shell } }
        function test_the_no_controller_text_stays_inside_its_card() {
            const o = createTemporaryObject(noController, root)
            o.active = true
            answer("companion.controllerPairLink", { url: "http://192.168.1.5/x" })
            o.statusText = "Couldn't connect to Controller. Turn on pairing on it again, or plug it in with a cable. ".repeat(3)   // a wordy language
            const said = find(o, i => i.text === o.statusText), code = find(o, i => (i.text || "").startsWith("Scan with your phone")), head = find(o, i => i.text === "No controller connected")
            const card = find(o, i => i.width === 1220)
            tryVerify(() => head.height > 0 && said.height > 200)
            wait(100)       // laid out
            const top = head.mapToItem(card, 0, 0).y, end = Math.max(said.mapToItem(card, 0, said.height).y, code.mapToItem(card, 0, code.height).y)
            verify(top >= 50 && end <= card.height - 50, top + " to " + end + " of " + card.height)
        }
        function test_any_key_or_click_closes_the_no_controller_screen() {
            for (const go of [() => keyClick(Qt.Key_K), () => mouseClick(root)]) {
                const o = createTemporaryObject(noController, root)
                o.active = true
                verify(o.visible)
                go()
                verify(!o.visible)
                o.destroy()
                wait(0)
            }
        }
        Component { id: osk; OnScreenKeyboard {} }
        function test_a_real_keyboard_types_into_the_on_screen_one() {
            const kb = createTemporaryObject(osk, root)
            let said = ""
            kb.typed.connect(t => said += t)
            kb.backspace.connect(() => said += "<")
            kb.enter.connect(() => said += "!")
            kb.forceActiveFocus()
            keyClick("H"); keyClick(Qt.Key_7); keyClick(Qt.Key_Backspace); keyClick(Qt.Key_Return)
            compare(said.toLowerCase(), "h7<!")
            said = ""
            kb.handle(Buttons.a)        // the pad's A: the key it is on
            compare(said, "q")
        }
        function test_hints_name_the_keyboards_keys_once_it_is_used() {
            compare(Buttons.label("lb"), "LB")
            Gamepad.keyboard = true
            compare(Buttons.label("lb"), "Q")
            compare(Buttons.padLabel("lb"), "LB")
            Gamepad.keyboard = false
        }
        function test_the_no_controller_screen_too() {
            const screen = open("NoControllerOverlay.qml", { visible: false })
            screen.visible = true; screen.visible = false; screen.visible = true
            const on = asked("system.bluetoothAutoPair").filter(c => c.params.active)
            compare(on.length, 2)
            on[0].answer({ active: false }, "")
            verify(screen.btAvailable)
            on[1].answer({ active: false }, "")
            verify(!screen.btAvailable)
        }

        // ---- the menu list ------------------------------------------------------
        Component { id: tallList; MenuList { width: 700; backed: false; topMargin: 20; bottomMargin: 20 } }
        function manyRows(n, heads) {
            const out = []
            for (let i = 0; i < n; i++) out.push(heads && i % 7 === 0 ? { heading: "H" + i } : { text: "Row " + i, action: () => {} })
            return out
        }
        // Whatever the rows become and wherever the page then puts the
        // selection, it ends in view: A never sets something unseen.
        function test_a_lists_selection_is_always_in_view() {
            const all = [], bad = []
            for (const height of [560, 791]) for (const heads of [false, true])
                for (const [n, from, m, to] of [[11, 7, 50, 0], [50, 0, 11, 9], [1, 0, 11, 8], [11, 9, 50, 49], [50, 49, 12, 2], [50, 30, 49, 25], [0, 0, 30, 17]]) {
                    const list = createTemporaryObject(tallList, root, { height: height, items: manyRows(n, heads) })
                    list.currentIndex = from
                    all.push({ list: list, items: manyRows(m, heads), to: to, was: [height, heads, n, from, m, to].join(" ") })
                    // Opened so, and only then given its place.
                    const late = createTemporaryObject(tallList, root, { height: 0, items: manyRows(m, heads), currentIndex: to })
                    all.push({ list: late, height: height, to: to, was: ["opened", height, heads, m, to].join(" ") })
                }
            const change = () => {
                for (const c of all) {
                    if (c.items) c.list.items = c.items
                    if (c.height) c.list.height = c.height
                    Qt.callLater(() => c.list.currentIndex = c.to)
                }
                wait(300)
                const unseen = () => all.filter(c => { const row = c.list.currentItem; return !row || !row.shown || row.heading })
                for (let i = 0; i < 40 && unseen().length; i++) wait(100)
                bad.push(...unseen().map(c => c.was))
            }
            change()
            // Again with the lists still moving from the last one.
            for (const c of all) c.list.currentIndex = c.list.items.length - 1
            wait(40)
            for (const c of all) { c.items = manyRows(45, false); c.to = 3; c.was += ", moving" }
            change()
            compare(bad.length, 0, bad.length + ": " + bad.join(" | "))
        }

        // ---- System -----------------------------------------------------------
        function test_the_version_is_not_guessed_before_it_is_known() {
            const tab = open("SystemTab.qml")
            const version = () => tab.items.find(r => r.id === "about").panel.facts[0]
            tab.refresh()
            verify(version().pending)
            compare(version().value, "")
            answer("updates.status", { installed: { tag: "v2026.12.25", commit: "4edbefae1" } })
            verify(!version().pending)
            compare(version().value, "v2026.12.25")
            tab.updates = {}
            compare(version().value, "Not a release")
        }
        function test_fresh_news_ends_couldnt_check() {
            const tab = open("SystemTab.qml")
            tab.refresh()
            for (const [name, status] of [["remote", "remote.status"], ["updates", "updates.status"]]) {
                answer(status, null, "no")
                verify(tab.failed[name])
                tab.refresh()
                Backend.notification(name + ".changed", { enabled: true })
                verify(!tab.failed[name], name)
                answer(status, { enabled: false })      // asked before that
                compare(tab[name].enabled, true)
                tab.refresh()
                answer(status, null, "no")
                verify(tab.failed[name])
            }
        }

        // ---- pairing for streaming ---------------------------------------------
        function pinFor(id) {
            const dialog = open("PairingDialog.qml")
            dialog.open({ id: id, name: id })
            dialog.pair()
            verify(dialog.busy)
            return dialog
        }
        function test_a_device_that_left_while_its_pin_was_checked() {
            const dialog = pinFor("a")
            Backend.notification("streaming.pairingRequested", { id: "b", name: "b" })
            Backend.notification("streaming.changed", { pending: [{ id: "b", name: "b" }] })
            compare(dialog.request.id, "a")
            answer("streaming.pair", null, "That PIN did not match.")
            compare(dialog.request.id, "b")
            compare(dialog.error, "")
            compare(shell.said.length, 1)
        }
        function test_a_device_that_still_waits_can_try_again() {
            const dialog = pinFor("a")
            Backend.notification("streaming.changed", { pending: [{ id: "a", name: "a" }, { id: "b", name: "b" }] })
            answer("streaming.pair", null, "That PIN did not match.")
            compare(dialog.request.id, "a")
            compare(dialog.error, "That PIN did not match.")
        }
        function test_the_next_device_after_one_that_gave_up() {
            const dialog = open("PairingDialog.qml")
            dialog.open({ id: "a", name: "a" })
            Backend.notification("streaming.changed", { pending: [{ id: "b", name: "b" }] })
            compare(dialog.request.id, "b")
            Backend.notification("streaming.changed", { pending: [] })
            compare(dialog.request, null)
        }

        // ---- long lists --------------------------------------------------------
        function theme(material) {
            const was = Themes.tokens
            Themes.tokens = Object.assign({}, was, { gel: Object.assign({}, was.gel, { material: material }) })
            return was
        }
        function friend(network, n, state) {
            return { key: network + ":" + n, id: String(n), network: network, name: network + " " + n, state: state, unread: 0 }
        }
        function friendsOf(counts) {
            const networks = Object.keys(counts).map(id => ({ id: id, state: "ready" }))
            const friends = []
            for (const id in counts) for (let n = 0; n < counts[id]; n++)
                friends.push(friend(id, n, n < 3 ? "online" : n < 5 ? "away" : "offline"))
            return { networks: networks, friends: friends, unread: 0, ready: true }
        }
        Component { id: friendsView; FriendsView { width: 1200; height: 680; shell: root.shellItem } }
        function listIn(item) { return find(item, i => i.visible && i.hasOwnProperty("highlightRangeMode") && i.hasOwnProperty("flowing")) }
        function strays(list) { return list.contentItem.children.filter(c => c.hasOwnProperty("lensBox") && c.index === -1 && c.visible).length }
        function test_friends_filter_leaves_no_rows_behind() {
            for (const material of ["gel", "liquid"]) {
                const was = theme(material)
                const view = createTemporaryObject(friendsView, root)
                view.overview = friendsOf({ steam: 60, epic: 32, discord: 26, fluxer: 0, gog: 0 })
                const list = listIn(view)
                tryCompare(list, "count", 118)
                const seen = []
                for (let round = 0; round < 12; round++) {
                    list.currentIndex = Math.min(20, list.count - 1)
                    list.positionViewAtIndex(list.currentIndex, ListView.Center)
                    wait(20)
                    // X is always said, on a network with no friends too.
                    const hint = view.hints.find(h => h.button === "x")
                    verify(hint, "no way on from " + view.filter)
                    view.nextFilter()
                    seen.push(view.filter)
                    compare(list.count, view.rows.length)
                    wait(20)
                    compare(strays(list), 0, material + " " + view.filter)
                    if (list.count) { compare(list.currentIndex, 0); verify(list.contentY - list.originY < 1, "not at the top") }
                }
                verify(seen.includes("fluxer") && seen.includes(""))
                Themes.tokens = was
            }
        }
        function test_an_empty_network_is_named() {
            const view = createTemporaryObject(friendsView, root)
            view.overview = friendsOf({ steam: 3, gog: 0 })
            view.filter = "gog"
            compare(view.hints.length, 1)
            compare(view.hints[0].button, "x")
            const said = find(view, i => i.text === "None of your %1 friends are here yet.".arg(view.networkName("gog")))
            verify(said && said.visible)
        }
        function test_friends_presence_keeps_the_selection() {
            const view = createTemporaryObject(friendsView, root)
            view.overview = friendsOf({ steam: 40 })
            const list = listIn(view)
            list.currentIndex = 20
            const key = list.currentItem.key
            const next = friendsOf({ steam: 40 })
            next.friends.splice(6, 5)              // some leave
            next.friends[30].state = "online"      // one comes on
            view.overview = next
            compare(list.count, 35)
            compare(list.currentItem.key, key)
            tryVerify(() => strays(list) === 0)
        }
        function inView(list) {
            const it = list.currentItem
            return !!it && it.y >= list.contentY - 1 && it.y + it.height <= list.contentY + list.height + 1
        }
        // At rest, however long a busy machine takes: ten looks alike.
        function settled(list) {
            let last = NaN, still = 0
            tryVerify(() => {
                still = Math.abs(list.contentY - last) < 0.01 ? still + 1 : 0
                last = list.contentY
                return still >= 10
            }, 10000, "the list does not come to rest")
        }
        function walk(list, what, across) {
            tryVerify(() => list.count === 30 && list.height > 0)
            list.forceActiveFocus()
            for (const key of across ? [Qt.Key_Right, Qt.Key_Left] : [Qt.Key_Down, Qt.Key_Up]) {
                for (let i = 0; i < 29; i++) {
                    keyClick(key)
                    tryVerify(() => inView(list), 1500, what + ": row " + list.currentIndex + " is out of view")
                }
                compare(list.currentIndex, key === Qt.Key_Down || key === Qt.Key_Right ? 29 : 0)
            }
        }
        function jobsOf(count, progress) {
            return Array.from({ length: count }, (_, i) => ({ id: i + 1, gameId: "steam:" + i, kind: "install", title: "Game " + i,
                                                              state: i ? "queued" : "running", progress: progress }))
        }
        function test_downloads_keep_the_selection_in_view() {
            for (const material of ["gel", "liquid"]) {
                const was = theme(material)
                Backend.jobs = jobsOf(30, 0.1)
                const list = listIn(open("DownloadsPage.qml"))
                walk(list, "Downloads " + material)
                // Progress leaves the scroll and the selection alone.
                list.currentIndex = 15
                tryVerify(() => inView(list))
                settled(list)
                const y = list.contentY
                for (let p = 2; p < 8; p++) { Backend.jobs = jobsOf(30, p / 10); wait(20) }
                verify(Math.abs(list.contentY - y) < 2, "progress scrolled the list")
                compare(list.currentIndex, 15)
                Backend.jobs = jobsOf(29, 0.9)      // one finished: a new count
                tryCompare(list, "currentIndex", 15)
                tryVerify(() => inView(list))
                Backend.jobs = []
                Themes.tokens = was
            }
        }
        // Hard-edged, a row's choices open under it in the same list.
        Component {
            id: treeList
            FocusScope {
                id: holder
                readonly property bool growsLists: true
                readonly property real footRoom: 124
                property var menu: null
                property var chosen: []
                property alias list: inner
                width: 1368; height: 876
                MenuList {
                    id: inner
                    anchors.fill: parent
                    focus: true
                    items: [
                        { key: "a", text: "A", panel: { current: 1, pick: v => holder.chosen = holder.chosen.concat([v]), options: [{ text: "One", value: 1 }, { text: "Two", value: 2 }] } },
                        { heading: "More" },
                        { key: "b", text: "B", rows: [{ key: "b1", text: "B1", panel: { current: "x", pick: v => holder.chosen = holder.chosen.concat([v]), options: [{ text: "X", value: "x" }, { text: "Y", value: "y" }] } }] },
                        { key: "c", text: "C", panel: { current: false, toggle: true, pick: v => holder.chosen = holder.chosen.concat([v]), options: [{ text: "On", value: true }, { text: "Off", value: false }] } },
                    ]
                }
            }
        }
        Component {
            id: inPanes
            FocusScope {
                property alias panes: panes
                property int gone: 0
                Keys.onPressed: event => { if (Buttons.is(event, Buttons.b)) { gone++; event.accepted = true } }
                PagesView {
                    id: panes
                    anchors.fill: parent
                    focus: true
                    shell: root.shellItem
                    title: "Settings"
                    pages: [{ key: "language", text: "Language", page: "LanguagePage.qml" }]
                }
            }
        }
        // ---- search: the player's games and the stores together ----------------
        Component { id: finder; SearchView { shell: root.shellItem; width: 1920; height: 1080 } }
        function test_search_has_your_games_then_the_stores() {
            if (!Theme.panes) return
            const all = [{ id: "a", title: "Altered Beast", installed: false }, { id: "b", title: "Red Dead", installed: false },
                         { id: "c", title: "Red Faction™", installed: true }, { id: "d", title: "Portal", installed: true }, { id: "e", title: "Bomber: Red", installed: false }]
            Backend.games = { revision: 0, all: all, get: id => all.find(g => g.id === id) || {} }
            const v = createTemporaryObject(finder, root)
            verify(!v.keys.length)
            v.typed = "red"
            compare(v.keys, ["g:c", "g:b", "g:e", "g:a"])       // installed, owned; Red Dead, a word of it, the rest
            compare(asked("store.search").length, 0)     // not at every letter
            v.askStores()
            v.askStores()
            compare(asked("store.search").length, 1)
            v.typed = "red "
            compare(asked("store.search").length, 1)     // a space asks nothing new
            const sold = [{ title: "Remastered", offers: [] }, { title: "RED FACTION", offers: [] }, { title: "Red Matter", offers: [] }]
            answer("store.search", { items: sold })
            compare(v.keys, ["g:c", "g:b", "g:e", "g:a", "s:1", "s:2"])      // what is the player's is not sold again
            tryVerify(() => v.current && v.current.id === "c" && v.mine)
            v.at = "store"
            compare(v.keys, ["s:0", "s:1", "s:2"])
            tryVerify(() => v.current && v.current.title === "RED FACTION" && !v.mine)
            v.at = "installed"
            compare(v.keys, ["g:c"])
            // The stores failing leaves the player's own; a late answer to an
            // earlier search is not shown.
            v.at = "all"
            v.typed = "portal"
            v.askStores()
            v.typed = "red"
            answer("store.search", { items: [{ title: "Portal 2", offers: [] }] })
            compare(v.keys, ["g:c", "g:b", "g:e", "g:a"])
            v.askStores()
            answer("store.search", null, "offline")
            verify(v.failed && !v.loading)
            compare(v.keys.length, 4)
            v.arrive()
            verify(!v.keys.length)
            v.destroy()
            Backend.games = null
        }
        // A page in a pane does not keep B: it leads to the categories, then out;
        // in the in-game menu straight back to the game.
        function test_b_leaves_a_page_in_a_pane() {
            if (!Theme.panes) return
            for (const over of [false, true]) {
                const held = createTemporaryObject(inPanes, root, { width: 1920, height: 1080 })
                held.panes.backLeaves = over
                answer("system.timezone", { zone: "Europe/London", zones: [{ id: "Europe/London", region: "Europe", city: "London" }] })
                held.forceActiveFocus()
                tryVerify(() => held.panes.page && held.panes.page.activeFocus)
                keyClick(Buttons.b)
                compare(held.gone, over ? 1 : 0)
                if (!over) {
                    verify(!held.panes.page.activeFocus)
                    keyClick(Buttons.b)
                    compare(held.gone, 1)
                }
            }
        }
        // Which press leads where is the layout's (Nav): beside its categories a
        // grid gives Left back to them; in tiers Left and Right turn the areas.
        Component { id: covers; GridView { width: 400; height: 400; cellWidth: 200; cellHeight: 200; model: 6; delegate: Item { } } }
        SignalSpy { id: turns; target: Nav; signalName: "turned" }
        function test_left_and_right_are_the_layouts() {
            if (!Theme.panes) return
            compare(Nav.areas.includes("search"), !Nav.tiers)
            compare([Nav.beside("downloads", -1), Nav.beside("downloads", 1)], ["friends", "settings"])
            compare([Nav.beside("home", -1), Nav.beside("store", 1)], ["", "apps"])
            compare([Nav.beside("apps", -1), Nav.beside("apps", 1)], ["store", Nav.tiers ? "friends" : "search"])
            const grid = createTemporaryObject(covers, root), press = (key, held) => ({ key: key, isAutoRepeat: !!held, accepted: false, modifiers: 0 })
            let outs = 0
            const out = () => outs++
            turns.clear()
            grid.currentIndex = 1
            for (const key of [Qt.Key_Left, Qt.Key_Right]) {
                const e = press(key)
                compare(Nav.fromGrid(grid, 2, e, out), Nav.tiers)
                compare(e.accepted, Nav.tiers)
            }
            compare(outs, 0)
            compare(turns.count, Nav.tiers ? 2 : 0)
            if (Nav.tiers) { compare(turns.signalArguments[0][0], -1); compare(turns.signalArguments[1][0], 1) }
            grid.currentIndex = 2
            verify(Nav.fromGrid(grid, 2, press(Qt.Key_Left), out))
            compare(outs, Nav.tiers ? 0 : 1)
            verify(Nav.fromGrid(grid, 2, press(Qt.Key_Left, true), out))      // held: no further
            compare(outs, Nav.tiers ? 0 : 1)
            compare(turns.count, Nav.tiers ? 3 : 0)
            for (const e of [press(Qt.Key_Return), press(Buttons.b)]) verify(!Nav.sideways(e) && !e.accepted)
            verify(Nav.goesIn(press(Qt.Key_Return)) && Nav.goesOut(press(Buttons.b)))
            compare(Nav.goesIn(press(Qt.Key_Right)), !Nav.tiers)
            compare(Nav.goesOut(press(Qt.Key_Left)), !Nav.tiers)
        }
        function test_a_row_opens_its_choices_under_it() {
            if (!Theme.panes) return
            const page = createTemporaryObject(treeList, root)
            const list = page.list
            const goIn = Nav.tiers ? Qt.Key_Return : Qt.Key_Right, goBack = Nav.tiers ? Buttons.b : Qt.Key_Left
            list.forceActiveFocus()
            verify(list.tree)
            keyClick(goIn)
            compare(list.openRow, 0)
            compare(list.lit.text, "One")            // on the one in use
            keyClick(Qt.Key_Down)
            keyClick(Qt.Key_Return)
            compare(page.chosen, [2])
            compare(list.openRow, -1)                // chosen: shut, and on its row
            compare(list.lit.text, "A")
            keyClick(Qt.Key_Down)                    // over the heading
            compare(list.lit.text, "B")
            keyClick(goIn); keyClick(goIn)
            compare(list.lit.text, "X")
            keyClick(goBack)                    // back a level at a time
            compare(list.lit.text, "B1")
            keyClick(goBack)
            compare(list.openRow, -1)
            compare(list.lit.text, "B")
            keyClick(Qt.Key_Down)
            tryCompare(list, "currentIndex", 3)
            keyClick(Qt.Key_Return)                  // On or off: at once, nothing opens
            compare(page.chosen, [2, true])
            compare(list.openRow, -1)
        }
        function test_achievements_keep_the_selection_in_view() {
            Backend.games = { get: () => null }
            for (const material of ["gel", "liquid"]) {
                const was = theme(material)
                const page = open("AchievementsPage.qml", { gameId: "steam:1" })
                answer("achievements.forGame", { sourceName: "Steam", total: 30, unlocked: 3, items:
                    Array.from({ length: 30 }, (_, i) => ({ name: "A" + i, description: "", unlocked: i < 3, icon: "", iconLocked: "", rarity: -1 })) })
                if (Theme.bladed) walk(find(page, i => i.visible && i.cellWidth !== undefined), "Achievements " + material, true)
                else walk(listIn(page), "Achievements " + material)
                Themes.tokens = was
            }
            Backend.games = null
        }

        // ---- spacing and motion (in every theme offered) -------------------------
        function test_covers_are_spaced_alike() {
            for (const gap of [32, 40]) for (let w = 700; w <= 2400; w += 37) for (const h of [330, 420, 560, 640, 700, 860, 1000]) {
                const f = Ui.gridFit(w, h, gap), at = [w, h, gap].join(" ")
                verify(f.gapX >= gap - 0.01 && f.gapY >= gap - 0.01, at + ": crowded " + f.gapX + " " + f.gapY)
                verify(Math.abs(f.gapX - f.gapY) <= 12.01, at + ": uneven " + f.gapX + " " + f.gapY)
                verify(Math.abs(f.columns * f.cardWidth + (f.columns - 1) * f.gapX - w) < 0.01, at + ": not flush with the sides")
                verify(f.height <= h + 0.01, at + ": taller than its space")
                verify(Math.abs(f.cardHeight - f.cardWidth * 1.5) < 0.01, at + ": covers are 2:3")
                compare(Math.floor(f.width / f.cellWidth), f.columns, at)
            }
        }
        Component { id: cover; GameCard { game: ({ title: "One", provider: "steam", installed: true }) } }
        function test_a_chosen_card_grows_in_place() {
            const card = createTemporaryObject(cover, root, { x: 200, y: 100 })
            const kicks = Motion.surgeCount, flow = Motion.flow
            compare(card.scale, 1)
            card.selected = true
            let most = 0
            for (let i = 0; i < 30; i++) { most = Math.max(most, card.scale); compare(card.x, 200); wait(10) }
            tryCompare(card, "scale", card.chosenScale)
            verify(card.chosenScale > 1 && card.chosenScale <= 1.03)
            verify(most <= card.chosenScale + 0.0001, "past the end: " + most)
            compare(Motion.surgeCount, kicks)      // the backdrop does not answer a step
            compare(Motion.flow, flow)
        }
        Component { id: entrance; Item { width: 10; height: 10; property alias enter: enter; Choreo { id: enter; kinds: ["regroup"] } } }
        function test_what_comes_in_settles_quickly() {
            verify(Motion.settleTime >= 120 && Motion.settleTime <= 160)
            verify(Motion.moveTime >= 100 && Motion.moveTime <= 180)
            compare(Motion.curve, Easing.OutCubic)
            const things = [0, 1, 2, 3].map(i => createTemporaryObject(entrance, root, { x: i * 20 }))
            Motion.cue("regroup", { sound: false })
            for (const t of things) { verify(t.enter.dy >= 0 && t.enter.dy <= 12, t.enter.dy); compare(t.enter.dy, things[0].enter.dy) }
            tryVerify(() => things.every(t => t.enter.dy === 0 && t.enter.fade === 1))
            Motion.reduced = true
            compare(Motion.settleTime, 0)
            compare(Motion.moveTime, 0)
            Motion.cue("regroup", { sound: false })
            for (const t of things) { compare(t.enter.dy, 0); compare(t.enter.fade, 1) }
            Motion.reduced = false
        }
        Component { id: question; ConfirmDialog { width: 1280; height: 720 } }
        function test_a_dialog_fades_in_place() {
            const dialog = createTemporaryObject(question, root)
            dialog.ask("Sure?", "It cannot be undone.", "Do it", null)
            const panel = find(dialog, i => i.hasOwnProperty("backsContent") && i.hasOwnProperty("flush"))
            verify(panel)
            for (let i = 0; i < 20; i++) {
                for (let p = panel; p && p !== root; p = p.parent) { compare(p.scale, 1); compare(p.transform.length, 0) }
                wait(10)
            }
            const title = find(dialog, i => i.text === "Sure?"), row = find(dialog, i => i.text === "Cancel")
            const box = title.mapToItem(panel, 0, 0)
            compare(box.x % 8, 0); compare(box.y % 8, 0)
            compare(row.mapToItem(panel, 0, 0).x, box.x)        // the rows' words in line with the question's
            verify(box.x >= 24)
            dialog.close()
        }
        Component { id: side; DetailPanel { width: 600; detail: ({ title: "Title", about: "Words", facts: [{ label: "A", value: "B" }], note: "Note" }) } }
        function test_a_panel_has_the_same_room_all_round() {
            const panel = createTemporaryObject(side, root)
            panel.height = panel.implicitHeight
            const top = find(panel, i => i.text === "Title"), foot = find(panel, i => i.text === "Note")
            tryVerify(() => panel.height === panel.implicitHeight)
            const a = top.mapToItem(panel, 0, 0), b = foot.mapToItem(panel, 0, foot.height)
            const room = Theme.panes ? 0 : Theme.inset      // hard-edged: no box, its words in line with the rows' beside it
            compare(a.x, Theme.panes ? 24 : room); compare(a.y, room)
            verify(Math.abs(panel.height - b.y - room) <= 1, panel.height - b.y)
        }
        Component { id: hintRow; HintBar { hints: [{ button: "a", text: "Open" }, { button: "b", text: "Back" }] } }
        function test_button_hints_are_a_band_across_the_foot() {
            if (!Theme.panes || Theme.bladed) return      // on a blade they are on the band across its foot
            const bare = createTemporaryObject(hintRow, root, { seated: true }), boxed = createTemporaryObject(hintRow, root, { areas: false })
            compare(boxed.width, root.width)
            compare(boxed.height, Theme.footHeight)
            compare(bare.shownHints.length, 2)
            // The bumpers say where they go, not that they go somewhere.
            const on = createTemporaryObject(zoned, root, { zone: "owned" }).children[0]
            compare(on.sides.map(h => h.button + " " + h.text), ["lb Installed", "rb Store"])
            compare(createTemporaryObject(hintRow, root).sides.length, 0)      // in no area, over the screen: nowhere
        }
        Component { id: zoned; Item { property string zone: ""; width: 1920; height: 1080; HintBar { hints: [{ button: "a", text: "Open" }] } } }
        function test_every_guide_has_the_games_controls_and_settings() {
            if (Theme.panes) {
                const keys = Panes.inGame(false).map(p => p.key)
                compare(keys[0], "quick")
                for (const k of ["quick", "performance", "controls", "friends", "power"]) verify(keys.includes(k), k)
                verify(!keys.includes("game"))
                return
            }
            if (!Theme.crossed) return
            const o = createTemporaryObject(guideRows, root, { shell: guideShell })
            const texts = o.items.map(i => i.text)
            for (const t of ["Resume", "Friends", "Achievements", "Controls", "Game settings", "Performance overlay", "Post-processing", "Quick settings", "Quit game"]) verify(texts.includes(t), t)
        }
        Component { id: guideRows; GuideRows {} }
        QtObject {
            id: guideShell
            property var social: ({ unread: 0 })
            property int friendsOnline: 2
            property var runningAchievements: null
            property var emulatorRows: []
            function perfLevelName() { return "Off" }
            function frameGenActive() { return false }
        }

        // ---- a port that needs the player's own copy -----------------------------
        function port(more) {
            return Object.assign({ port: { slug: "x", consoles: ["Nintendo 64"] }, title: "X", how: "rom", description: "About it.",
                                   needs: [{ id: "a", label: "The game (USA)", state: "missing", versions: [] }] }, more || {})
        }
        function test_a_port_says_what_it_needs_and_looks_for_it() {
            const page = open("PortPage.qml", { game: { title: "X", port: { slug: "x" } } })
            answer("ports.detail", port())
            answer("ports.requestRom", { url: "http://192.168.1.5:80/send/K7M4PX", kind: "rom", facts: { name: "The game (USA)", platform: "Nintendo 64", version: "", formats: "Z64, ZIP" } })
            verify(page.asks)
            verify(find(page, i => i.text === "192.168.1.5:80/send/K7M4PX"))
            verify(find(page, i => (i.text || "").includes("provide the ROM file required")))
            verify(!find(page, i => /30 minutes|RomM again|Send it/.test(i.text || "")))
            page.checkFiles()
            answer("ports.checkFiles", { found: [], missing: ["The game (USA)"], why: "" })
            compare(page.looked, "The game (USA) was not found.")
            page.checkFiles()
            answer("ports.checkFiles", { found: [{ label: "The game (USA)", where: "console" }], missing: [], why: "" })
            answer("ports.detail", port({ needs: [{ id: "a", label: "The game (USA)", state: "console", versions: [] }] }))
            verify(!page.asks)
        }
        function test_what_to_uninstall_is_asked_for_each_part() {
            const sheet = createTemporaryObject(uninstalls, root, { shell: shell })
            sheet.ask({ id: "g", title: "G" })
            const last = asked("library.uninstallParts")
            compare(last.length, 1)
        }
        Component { id: uninstalls; UninstallSheet { anchors.fill: parent } }

        Component { id: block; ChosenBlock { width: 200; height: 72 } }
        function test_only_what_is_chosen_is_bright() {
            if (!Theme.hard) return
            const at = (chosen, inUse, y) => grabImage(createTemporaryObject(block, root, { chosen: chosen, inUse: inUse, y: y, z: 1000 }))
            const same = (image, x, y, c) => verify(Qt.colorEqual(image.pixel(x, y), c), image.pixel(x, y) + " is not " + c)
            const chosen = at(true, false, 0), used = at(false, true, 100), both = at(true, true, 200)
            same(chosen, 100, 36, Theme.accent)
            same(both, 100, 36, Theme.accent)
            same(both, 100, 9, Theme.accent)
            same(used, 100, 36, Theme.neutralButton)
            same(used, 100, 0, Theme.neutralButton)
        }
        function test_every_system_has_a_kind() {
            compare(["windows", "linux", "arcade", "gba", "psp", "ps2", "snes"].map(p => Sources.kindOf(p)),
                    ["pc", "pc", "arcade", "handheld", "handheld", "console", "console"])
        }
        Component { id: slab; GlassBlock { } }
        function test_one_piece_of_glass_with_words_that_read() {
            if (!Theme.glassy) return
            verify(Theme.panes && !Theme.hard)
            const made = (chosen, flat) => find(createTemporaryObject(block, root, { chosen: chosen, inUse: !chosen, flat: flat }), i => i.depth !== undefined && i.corner !== undefined)
            verify(made(true, false))
            verify(!made(true, true))           // on a sheet, which is the glass
            verify(!made(false, false))         // where you are: flat
            const lin = v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
            const was = Theme.flavour, depth = createTemporaryObject(slab, root).depth
            for (const f of Theme.flavours) {
                Theme.flavour = f.id
                const a = Theme.accent, l = 0.2126 * lin(a.r * depth) + 0.7152 * lin(a.g * depth) + 0.0722 * lin(a.b * depth)
                verify(1.05 / (l + 0.05) >= 4.5, f.id + ": " + 1.05 / (l + 0.05))
            }
            Theme.flavour = was
            compare(new Set([Theme.textSmall, Theme.textBody, Theme.textLarge, Theme.textTitle, Theme.textHero]).size, 3)
        }
        function test_words_read_on_the_selection() {
            if (!Themes.tokens.gel.autoText) return
            const lin = v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
            const light = c => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)
            const ratio = (a, b) => (Math.max(light(a), light(b)) + 0.05) / (Math.min(light(a), light(b)) + 0.05)
            const was = Theme.flavour
            for (const f of Theme.flavours) {
                Theme.flavour = f.id
                for (const on of [Theme.accent, Theme.bad])      // a row, and one that erases something
                    verify(ratio(Theme.selectedText, on) >= 4.5, f.id + ": " + ratio(Theme.selectedText, on))
                if (Theme.hard) verify(ratio(Theme.text, Theme.neutralButton) >= 4.5, "on the grey")
                verify(ratio(Theme.accentText, Theme.glass) >= 4.5, f.id + " as words")
                verify(ratio(Theme.accent, Theme.background) >= 3, f.id + " as an edge")
            }
            Theme.flavour = was
        }

        // ---- post-processing, in-game guide, shaders & overlay -----------------
        function sampleFrameGen(over) {
            const base = {
                layer: true, makoInstalled: true, lsfgInstalled: true, vkbasaltInstalled: true,
                backend: "mako", backends: ["mako", "lsfg"], models: ["mako-fg", "lossless-scaling"],
                lsfgModels: ["lsfg-3.1", "lsfg-4.0"], fgModes: ["fixed", "adaptive"],
                targetFpsChoices: [0, 60, 90, 120], gpuHeadrooms: [0, 5, 10, 15, 20],
                hdrQualities: ["performance", "balanced", "quality"],
                scalingMethods: ["mako", "ls1", "native"], scalingFactors: [1.25, 1.5, 1.75, 2.0],
                multipliers: [2, 3, 4], losslessInstalled: false, losslessOwned: false, reason: "",
                shaderCatalog: [{ id: "clarity", label: "Clarity" }, { id: "vibrance", label: "Vibrance" }],
                settings: {
                    backend: "mako", frameGenEnabled: true, fgMode: "fixed", targetFps: 0,
                    multiplier: 2, flowScale: 0.8, performance: true, model: "mako-fg",
                    lsfgModel: "lsfg-3.1", ultraPerformance: false, antiLag: false, gpuHeadroom: 0,
                    hdrQuality: "performance", scaling: false, scalingMethod: "mako",
                    scalingFactor: 1.5, scalingSharpness: 0.8, scalingAntiAliasing: false,
                    shaders: false, shaderSharpening: "none", shaderAntiAliasing: "none",
                    shaderEffects: []
                },
                running: { gameId: "steam:10", active: true, settings: null }
            }
            const merged = Object.assign({}, base, over || {})
            if (over && over.settings) merged.settings = Object.assign({}, base.settings, over.settings)
            if (merged.running && merged.running.active && !merged.running.settings) merged.running.settings = merged.settings
            return merged
        }
        Component {
            id: mockGuide
            QtObject {
                property var frameGen: null
                property var askRestart: null
                property var settings: ({ items: [] })
            }
        }
        function test_in_game_guide_has_no_web_browser_and_full_postprocessing() {
            shell.runningId = "steam:10"
            shell.runningGame = { id: "steam:10", title: "Demo" }
            const gamePage = open("InGamePage.qml", { part: "game", guide: createTemporaryObject(mockGuide, root) })
            verify(!gamePage.gameRows.some(r => r.key === "web"))

            let askedRestart = 0
            const guideObj = createTemporaryObject(mockGuide, root, { frameGen: sampleFrameGen(), askRestart: () => { askedRestart++ } })
            const pp = open("InGamePage.qml", { part: "performance", guide: guideObj })
            compare(pp.title, "Post-processing")
            answer("framegen.gamePresets", { gameId: "steam:10", active: "", presets: [{ id: "p1", name: "Warm" }] })
            const keys = () => pp.performanceRows.map(r => r.key)
            verify(keys().includes("frameGenEnabled"))
            verify(keys().includes("multiplier"))
            verify(keys().includes("fgMode"))
            verify(keys().includes("scaling"))
            verify(keys().includes("antiLag"))
            verify(keys().includes("hdrQuality"))
            verify(keys().includes("shaders-menu"))
            compare(pp.performanceRows.find(r => r.key === "frameGenEnabled").text, "Frame generation")

            // Turning Frame generation Off hides Multiplier while keeping Post-processing controls.
            pp.performanceRows.find(r => r.key === "frameGenEnabled").panel.pick(false)
            compare(asked("framegen.set").slice(-1)[0].params.frameGenEnabled, false)
            answer("framegen.set", sampleFrameGen({ settings: { frameGenEnabled: false } }))
            verify(!pp.performanceRows.some(r => r.key === "multiplier"))
            verify(pp.performanceRows.some(r => r.key === "scaling"))
            verify(pp.performanceRows.some(r => r.key === "shaders-menu"))

            // Single-level Built-in filters list & top-level ReShade presets row.
            const shRow = pp.performanceRows.find(r => r.key === "shaders-menu")
            compare(shRow.text, "Built-in filters")
            const subItems = Theme.panes ? shRow.rows : shRow.panel.options
            verify(subItems.some(r => r.text === "Clarity"))
            verify(subItems.some(r => r.text === "Vibrance"))
            verify(!subItems.some(r => r.text === "Enable shaders"))
            verify(!subItems.some(r => r.text === "Shader sharpening"))
            verify(!subItems.some(r => r.text === "Shader anti-aliasing"))
            verify(pp.performanceRows.some(r => r.key === "reshade-presets" && r.text === "ReShade presets"))
            verify(pp.performanceRows.some(r => r.key === "shaderSharpening"))
            verify(pp.performanceRows.some(r => r.key === "shaderAntiAliasing"))
            subItems.find(r => r.text === "Clarity").action()
            compare(asked("framegen.set").slice(-1)[0].params.shaderEffects, ["clarity"])
            answer("framegen.set", sampleFrameGen({ settings: { shaders: true, shaderEffects: ["clarity"] } }))
            const shRow2 = pp.performanceRows.find(r => r.key === "shaders-menu")
            const sub2 = Theme.panes ? shRow2.rows : shRow2.panel.options
            const clarity2 = sub2.find(r => r.text === "Clarity")
            verify((clarity2.value || clarity2.detail || "").includes("\u2713"))
            sub2.find(r => r.text === "Vibrance").action()
            compare(asked("framegen.set").slice(-1)[0].params.shaderEffects, ["clarity", "vibrance"])

            // Inactive game prompts restart when turning on post-processing.
            guideObj.frameGen = sampleFrameGen({ running: { gameId: "steam:10", active: false, settings: null } })
            pp.performanceRows.find(r => r.key === "postproc").action()
            compare(askedRestart, 1)

            shell.runningId = ""
            shell.runningGame = ({})
        }
        function test_framegen_page_folds_overlay_and_separates_toggle_and_shaders() {
            const page = open("FrameGenPage.qml", { part: "framegen" })
            compare(page.title, "Post-processing")
            answer("framegen.status", sampleFrameGen({ running: null }))
            answer("perfoverlay.status", { level: 1, levels: [] })
            const rows = page.flatRows
            verify(rows.some(r => r.key === "overlay"))
            verify(rows.some(r => r.key === "frameGenEnabled" && r.text === "Frame generation"))
            verify(rows.some(r => r.key === "multiplier"))
            verify(rows.some(r => r.key === "shaders-menu" && r.text === "Built-in filters"))
            verify(rows.some(r => r.key === "shaderSharpening"))
            verify(rows.some(r => r.key === "shaderAntiAliasing"))

            const perfPart = open("FrameGenPage.qml", { part: "performance" })
            compare(perfPart.title, "Overlay")
        }
        function test_game_manage_postprocessing_exposes_mako_controls() {
            const owner = {
                gameId: "steam:42", game: { id: "steam:42", title: "Test Game" },
                frameGen: { gameId: "steam:42", mode: "on", enabled: true, emulated: false, reason: "", preset: null, presetsCount: 0 },
                perfGame: 0, loadFrameGen: () => {}
            }
            const page = open("GameManagePage.qml", { part: "performance", owner: owner, gameId: "steam:42", gameTitle: "Test Game" })
            compare(page.title, "Post-processing")
            answer("framegen.status", sampleFrameGen({ running: null }))
            answer("framegen.gamePresets", { gameId: "steam:42", active: "", presets: [] })
            const keys = page.performanceRows.map(r => r.key)
            verify(keys.includes("framegen"))
            verify(keys.includes("overlay"))
            verify(keys.includes("shaders-menu"))
            verify(keys.includes("reshade-presets"))
            verify(keys.includes("frameGenEnabled"))
            verify(keys.includes("multiplier"))
            verify(keys.includes("scaling"))
            verify(keys.includes("antiLag"))
            verify(keys.includes("shaderSharpening"))
            verify(keys.includes("shaderAntiAliasing"))
        }
    }
}
