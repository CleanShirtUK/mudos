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
}
