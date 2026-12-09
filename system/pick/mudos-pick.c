/* Preloaded into PC ports while they run: a port that asks for the game
 * with GTK's file dialog (nativefiledialog, as N64Recomp's recompilations
 * use) gets the file the console already has, MUDOS_PICK_FILE, or for a
 * folder MUDOS_PICK_FOLDER, at once and without the dialog ever showing:
 * a mouse-driven window the controller could not use. A dialog with no
 * answer (saving, say) is the game's own, as before.
 *
 * GTK and GLib are looked up when called, so the library loads into any
 * program (a shell script, a game without GTK) and does nothing there. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

enum { ACCEPT = -3, CANCEL = -6 };
enum { OPEN = 0, SAVE = 1, FOLDER = 2 };

static void *answered;
static char *answer;

static void *gtk(const char *name) { return dlsym(RTLD_DEFAULT, name); }
static void *next(const char *name) { return dlsym(RTLD_NEXT, name); }

static int is_chooser(void *widget)
{
    unsigned long (*type)(void) = gtk("gtk_file_chooser_get_type");
    int (*is_a)(void *, unsigned long) = gtk("g_type_check_instance_is_a");
    return widget && type && is_a && is_a(widget, type());
}

static const char *answer_for(void *chooser)
{
    int (*action)(void *) = gtk("gtk_file_chooser_get_action");
    int a = action ? action(chooser) : OPEN;
    const char *path = a == OPEN ? getenv("MUDOS_PICK_FILE") : a == FOLDER ? getenv("MUDOS_PICK_FOLDER") : NULL;
    return path && *path ? path : NULL;
}

static int answers(void *dialog)
{
    const char *path;
    if (!is_chooser(dialog) || !(path = answer_for(dialog))) {
        answered = NULL;
        return 0;
    }
    free(answer);
    answer = strdup(path);
    answered = dialog;
    return 1;
}

static char *copy(const char *s)
{
    char *(*g_strdup)(const char *) = gtk("g_strdup");
    return g_strdup ? g_strdup(s) : NULL;
}

int gtk_dialog_run(void *dialog)
{
    if (answers(dialog))
        return ACCEPT;
    int (*real)(void *) = next("gtk_dialog_run");
    return real ? real(dialog) : CANCEL;
}

int gtk_native_dialog_run(void *dialog)
{
    if (answers(dialog))
        return ACCEPT;
    int (*real)(void *) = next("gtk_native_dialog_run");
    return real ? real(dialog) : CANCEL;
}

void gtk_widget_show_all(void *widget)
{
    if (is_chooser(widget) && answer_for(widget))
        return;                         /* answered before it would show */
    void (*real)(void *) = next("gtk_widget_show_all");
    if (real)
        real(widget);
}

char *gtk_file_chooser_get_filename(void *chooser)
{
    if (chooser && chooser == answered)
        return copy(answer);
    char *(*real)(void *) = next("gtk_file_chooser_get_filename");
    return real ? real(chooser) : NULL;
}

void *gtk_file_chooser_get_filenames(void *chooser)
{
    if (chooser && chooser == answered) {
        void *(*append)(void *, void *) = gtk("g_slist_append");
        return append ? append(NULL, copy(answer)) : NULL;
    }
    void *(*real)(void *) = next("gtk_file_chooser_get_filenames");
    return real ? real(chooser) : NULL;
}
