import QtQuick
import QtTest
import MudosTested

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "Ui"
    // Two pages; the first has hints and a sheet with hints of its own.
    Item {
        Item { id: page
            Item { id: pageHints }
            Item { id: sheet; Item { id: sheetHints } }
            Item { id: question }
        }
        Item { id: other; Item { id: otherHints } }
    }
    function init() { Ui.modals = [] }
    function test_page_hints_step_back() {
        verify(!Ui.behindModal(pageHints))
        Ui.modalShown(sheet, true)
        verify(Ui.behindModal(pageHints))
        verify(!Ui.behindModal(sheetHints))
        verify(!Ui.behindModal(otherHints))
        Ui.modalShown(sheet, false)
        verify(!Ui.behindModal(pageHints))
    }
    function test_question_over_a_sheet() {
        Ui.modalShown(sheet, true)
        Ui.modalShown(question, true)
        verify(Ui.behindModal(sheetHints))
        Ui.modalShown(question, false)
        verify(!Ui.behindModal(sheetHints))
        verify(Ui.behindModal(pageHints))
    }
    function test_shown_twice_closes_once() {
        Ui.modalShown(sheet, true)
        Ui.modalShown(sheet, true)
        Ui.modalShown(sheet, false)
        compare(Ui.modals.length, 0)
    }

    function store(over) { return Object.assign({ available: true, needsAccount: true, account: null }, over) }
    function test_nobody_signed_in() {
        verify(Ui.nobodySignedIn([store(), store()]))
        verify(!Ui.nobodySignedIn([store(), store({ account: { name: "x" } })]))
    }
    // Nothing to sign in to, or not known yet: don't send anyone to Accounts.
    function test_no_store_to_sign_in_to() {
        verify(!Ui.nobodySignedIn([]))
        verify(!Ui.nobodySignedIn(undefined))
        verify(!Ui.nobodySignedIn([store({ needsAccount: false }), store({ available: false })]))
    }

    // The model of a list, in the order of its keys.
    ListModel { id: keyed }
    SignalSpy { id: removals; target: keyed; signalName: "rowsRemoved" }
    function keysNow() { const out = []; for (let i = 0; i < keyed.count; i++) out.push(keyed.get(i).key); return out.join("") }
    function test_sync_keys_data() {
        return [{ tag: "runs", from: "abcdefgh", to: "adh", removals: 2 },
                { tag: "ends", from: "abcdef", to: "cd", removals: 2 },
                { tag: "nothing kept", from: "abc", to: "xyz", removals: 1 },
                { tag: "emptied", from: "abc", to: "", removals: 1 },
                { tag: "from empty", from: "", to: "abc", removals: 0 },
                { tag: "moved and new", from: "abcd", to: "dxab", removals: 1 },
                { tag: "same", from: "abc", to: "abc", removals: 0 }]
    }
    function test_sync_keys(row) {
        keyed.clear()
        for (const k of row.from) keyed.append({ key: k })
        removals.clear()
        Ui.syncKeys(keyed, row.to.split("").filter(k => k))
        compare(keysNow(), row.to)
        compare(removals.count, row.removals)
    }
}
