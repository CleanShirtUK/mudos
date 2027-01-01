#include "themes.h"

#include <QColor>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QFontDatabase>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLoggingCategory>
#include <QSettings>
#include <QStandardPaths>

Q_LOGGING_CATEGORY(lcThemes, "mudos.themes")

namespace {
const QString builtinRoot = QStringLiteral(":/qt/qml/Mudos/themes");
const QString settingsKey = QStringLiteral("appearance/theme");

bool looksLikeColour(const QString &s) { return s.startsWith('#') && QColor::isValidColorName(s); }

QString userRoot()
{
    return QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + "/mudos/themes";
}
}

Themes::Themes(QObject *parent) : QObject(parent)
{
    QDir().mkpath(userRoot());
    connect(&m_watcher, &QFileSystemWatcher::directoryChanged, this, &Themes::rescan);
    connect(&m_watcher, &QFileSystemWatcher::fileChanged, this, &Themes::rescan);
    m_current = QSettings().value(settingsKey, defaultId).toString();
    rescan();
}

QStringList Themes::searchDirs() const
{
    return { builtinRoot, QStringLiteral("/usr/share/mudos/themes"), userRoot() };
}

void Themes::rescan()
{
    m_dirs.clear();
    QHash<QString, QVariantMap> found;
    for (const QString &root : searchDirs()) {
        const bool builtin = root == builtinRoot;
        for (const QString &id : QDir(root).entryList(QDir::Dirs | QDir::NoDotAndDotDot, QDir::Name)) {
            const QString dir = root + '/' + id;
            QFile f(dir + "/theme.json");
            if (!f.open(QIODevice::ReadOnly))
                continue;
            const QJsonObject o = QJsonDocument::fromJson(f.readAll()).object();
            // Archived for now (Aqua and Teletext; v1 is Neubrutalism,
            // Crossbar, Blades and Liquid): kept, and aqua-glass still
            // underlies every theme's tokens, but not offered; a console set
            // to one gets the default.
            if (builtin && o.value("archived").toBool())
                continue;
            m_dirs.insert(id, dir);
            // Enough of the look to draw a preview card on Appearance: its
            // background, edges and corner, its colours, and which of them it
            // starts with (for a theme with no picture of itself).
            const QJsonArray flavours = o.value("flavours").toArray();
            QStringList colours;
            QString accent;
            for (const QJsonValue &v : flavours) {
                const QJsonObject fl = v.toObject();
                colours << fl.value("color").toString();
                if (fl.value("id").toString() == o.value("defaultFlavour").toString())
                    accent = fl.value("color").toString();
            }
            if (accent.isEmpty() && !colours.isEmpty())
                accent = colours.first();
            // A real screenshot of the theme, when it ships one (preview.jpg).
            QString preview;
            if (QFile::exists(dir + "/preview.jpg"))
                preview = dir.startsWith(':') ? "qrc" + dir + "/preview.jpg"
                                              : QUrl::fromLocalFile(dir + "/preview.jpg").toString();
            found.insert(id, { { "id", id },
                               { "name", o.value("name").toString(id) },
                               { "author", o.value("author").toString() },
                               { "description", o.value("description").toString() },
                               { "layout", o.value("layout").toString() },
                               { "background", o.value("colors").toObject().value("background").toString() },
                               { "surface", o.value("colors").toObject().value("surfaceHigh").toString() },
                               { "rim", o.value("surface").toObject().value("rim").toString() },
                               { "text", o.value("colors").toObject().value("text").toString() },
                               { "rimWidth", o.value("surface").toObject().value("rimWidth").toInt(1) },
                               { "radius", o.value("shape").toObject().value("radius").toInt(10) },
                               { "offset", o.value("focus").toObject().value("offset").toInt(0) },
                               { "offsetColor", o.value("focus").toObject().value("offsetColor").toString() },
                               { "accent", accent },
                               { "colours", colours },
                               { "preview", preview },
                               { "builtin", builtin } });
        }
    }
    QVariantList list;
    if (found.contains(defaultId))
        list << found.take(defaultId);      // the default first
    QStringList ids = found.keys();
    ids.sort(Qt::CaseInsensitive);
    for (const QString &id : ids)
        list << found.value(id);
    m_available = list;
    emit availableChanged();
    watch();
    load();
}

void Themes::watch()
{
    if (!m_watcher.directories().isEmpty())
        m_watcher.removePaths(m_watcher.directories());
    if (!m_watcher.files().isEmpty())
        m_watcher.removePaths(m_watcher.files());
    QStringList paths { userRoot() };
    for (const QString &id : QDir(userRoot()).entryList(QDir::Dirs | QDir::NoDotAndDotDot)) {
        paths << userRoot() + '/' + id;
        if (QFileInfo::exists(userRoot() + '/' + id + "/theme.json"))
            paths << userRoot() + '/' + id + "/theme.json";
    }
    m_watcher.addPaths(paths);
}

QString Themes::dirOf(const QString &id) const { return m_dirs.value(id); }

QVariantMap Themes::read(const QString &dir, QStringList &problems) const
{
    QFile f(dir + "/theme.json");
    if (!f.open(QIODevice::ReadOnly)) {
        problems << QStringLiteral("theme.json could not be read");
        return {};
    }
    QJsonParseError err;
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll(), &err);
    if (!doc.isObject()) {
        problems << QStringLiteral("theme.json is not valid: %1 (at %2)").arg(err.errorString()).arg(err.offset);
        return {};
    }
    return doc.object().toVariantMap();
}

QVariantMap Themes::merge(const QVariantMap &base, const QVariantMap &over, const QString &at,
                          QStringList &problems)
{
    QVariantMap out = base;
    for (auto it = over.cbegin(); it != over.cend(); ++it) {
        const QString key = at.isEmpty() ? it.key() : at + '.' + it.key();
        if (!base.contains(it.key())) {
            out.insert(it.key(), it.value());   // extra: names, notes, newer keys
            continue;
        }
        const QVariant &was = base.value(it.key());
        const QVariant &now = it.value();
        const auto kind = [](const QVariant &v) {
            switch (v.typeId()) {
            case QMetaType::QVariantMap: return 'm';
            case QMetaType::QVariantList: return 'l';
            case QMetaType::QString: return 's';
            case QMetaType::Bool: return 'b';
            default: return v.canConvert<double>() ? 'n' : '?';
            }
        };
        if (kind(was) != kind(now)) {
            problems << QStringLiteral("%1: wrong kind of value, using the default").arg(key);
            continue;
        }
        if (kind(was) == 'm') {
            out.insert(it.key(), merge(was.toMap(), now.toMap(), key, problems));
        } else if (kind(was) == 's' && looksLikeColour(was.toString()) && !looksLikeColour(now.toString())) {
            problems << QStringLiteral("%1: \"%2\" is not a colour, using the default").arg(key, now.toString());
        } else {
            out.insert(it.key(), now);          // lists are replaced whole
        }
    }
    return out;
}

void Themes::load()
{
    QStringList problems;
    QVariantMap tokens = read(builtinRoot + '/' + schemaBaseId, problems);
    QString id = m_current;
    if (!m_dirs.contains(id)) {
        // Removed since it was chosen, or archived. Not a problem to report:
        // nothing is wrong with the theme shown.
        qCInfo(lcThemes) << id << "is not here; using the default";
        id = m_dirs.contains(defaultId) ? defaultId : schemaBaseId;
    }
    m_used = id;
    m_dir = dirOf(id);
    if (id != schemaBaseId || m_dir != builtinRoot + '/' + schemaBaseId) {
        QStringList own;
        const QVariantMap over = read(m_dir, own);
        problems << own;
        tokens = merge(tokens, over, QString(), problems);
    }
    // A theme needs at least one colour to choose.
    if (tokens.value("flavours").toList().isEmpty()) {
        problems << QStringLiteral("flavours: none given, using the default");
        QStringList ignore;
        tokens.insert("flavours", read(builtinRoot + '/' + schemaBaseId, ignore).value("flavours"));
    }
    const QVariantMap type = tokens.value("type").toMap();
    for (const QVariant &font : type.value("fonts").toList()) {
        const QUrl url = asset(font.toString());
        if (url.isEmpty() || QFontDatabase::addApplicationFont(url.isLocalFile() ? url.toLocalFile() : ':' + url.path()) < 0)
            problems << QStringLiteral("type.fonts: %1 could not be loaded").arg(font.toString());
    }
    for (const QString &p : problems)
        qCWarning(lcThemes) << id << p;
    m_tokens = tokens;
    m_problems = problems;
    emit changed();
}

void Themes::setCurrent(const QString &id)
{
    if (id == m_current && id == m_used)
        return;
    m_current = id;
    QSettings().setValue(settingsKey, id);
    load();
}

QUrl Themes::assetOrBase(const QString &path) const
{
    const QUrl own = asset(path);
    if (!own.isEmpty() || path.isEmpty() || QDir::isAbsolutePath(path) || path.split('/').contains(".."))
        return own;
    const QString file = QDir::cleanPath(builtinRoot + '/' + schemaBaseId + '/' + path);
    return QFileInfo::exists(file) ? QUrl(QStringLiteral("qrc") + file) : QUrl();
}

QUrl Themes::asset(const QString &path) const
{
    if (path.isEmpty() || m_dir.isEmpty() || QDir::isAbsolutePath(path) || path.split('/').contains(".."))
        return {};
    const QString file = QDir::cleanPath(m_dir + '/' + path);
    if (!QFileInfo::exists(file))
        return {};
    if (file.startsWith(':'))
        return QUrl(QStringLiteral("qrc") + file);
    // A link must not lead out of the theme's folder.
    const QString real = QFileInfo(file).canonicalFilePath();
    if (!real.startsWith(QFileInfo(m_dir).canonicalFilePath() + '/'))
        return {};
    return QUrl::fromLocalFile(real);
}
