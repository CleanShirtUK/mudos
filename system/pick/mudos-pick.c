/* Preloaded into PC ports while they run: a port that asks for the game
 * with GTK's file dialog (nativefiledialog, as N64Recomp's recompilations
 * use) gets the file the console already has, MUDOS_PICK_FILE, or for a
 * folder MUDOS_PICK_FOLDER, at once and without the dialog ever showing:
 * a mouse-driven window the controller could not use. A dialog with no
 * answer (saving, say) is the game's own, as before.
 *
 * MUDOS_PICK_EXTRA ("keys=/path;firmware=/path") answers a dialog whose
 * title or file filters name one of those words with that path instead:
 * a port asking for the Switch's prod.keys gets the console's own.
 *
 * GTK and GLib are looked up when called, so the library loads into any
 * program (a shell script, a game without GTK) and does nothing there. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>
#include <sys/stat.h>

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

/* What the dialog says it is for: its title and its filters' names, lower case. */
static void describe(void *chooser, char *out, size_t size)
{
    const char *(*title)(void *) = gtk("gtk_window_get_title");
    void *(*filters)(void *) = gtk("gtk_file_chooser_list_filters");
    const char *(*name)(void *) = gtk("gtk_file_filter_get_name");
    void (*free_list)(void *) = gtk("g_slist_free");
    out[0] = 0;
    const char *t = title ? title(chooser) : NULL;
    if (t)
        strncat(out, t, size - strlen(out) - 1);
    if (filters && name) {
        void *list = filters(chooser);
        for (struct node { void *data; struct node *next; } *n = list; n; n = n->next) {
            const char *f = name(n->data);
            if (f && strlen(out) + strlen(f) + 2 < size) {
                strcat(out, " ");
                strcat(out, f);
            }
        }
        if (free_list)
            free_list(list);
    }
    for (char *c = out; *c; c++)
        *c = (char)tolower((unsigned char)*c);
}

/* The console's own keys or firmware, when the dialog asks for them. */
static const char *extra_for(void *chooser, int action)
{
    static char path[4096];
    const char *extra = getenv("MUDOS_PICK_EXTRA");
    char about[2048];
    if (!extra || !*extra)
        return NULL;
    describe(chooser, about, sizeof about);
    for (const char *p = extra; *p;) {
        const char *eq = strchr(p, '='), *end = strchr(p, ';');
        if (!end)
            end = p + strlen(p);
        if (eq && eq < end && (size_t)(end - eq - 1) < sizeof path) {
            char word[64] = {0};
            size_t len = (size_t)(eq - p) < sizeof word - 1 ? (size_t)(eq - p) : sizeof word - 1;
            memcpy(word, p, len);
            memcpy(path, eq + 1, (size_t)(end - eq - 1));
            path[end - eq - 1] = 0;
            struct stat st;
            if (*word && strstr(about, word) && stat(path, &st) == 0
                && (action == FOLDER ? S_ISDIR(st.st_mode) : S_ISREG(st.st_mode)))
                return path;
        }
        p = *end ? end + 1 : end;
    }
    return NULL;
}

static const char *answer_for(void *chooser)
{
    int (*action)(void *) = gtk("gtk_file_chooser_get_action");
    int a = action ? action(chooser) : OPEN;
    if (a == SAVE)
        return NULL;
    const char *own = extra_for(chooser, a);
    if (own)
        return own;
    const char *path = a == OPEN ? getenv("MUDOS_PICK_FILE") : getenv("MUDOS_PICK_FOLDER");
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
