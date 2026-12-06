pragma Singleton
import QtQuick

// Shell-wide state no single page owns.
QtObject {
    // Side sheets open now (OptionsSheet): the top bar steps back under them.
    property int sheetsOpen: 0
}
