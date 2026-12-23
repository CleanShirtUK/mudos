#include "gamemodel.h"
#include "backend.h"

#include <QCollator>
#include <QJsonObject>
#include <QMap>

GameModel::GameModel(QObject *parent) : QAbstractListModel(parent) {
    m_revisionTimer.setSingleShot(true);
    connect(&m_revisionTimer, &QTimer::timeout, this, [this] {
        m_sinceRevision.restart();
        emit countChanged();
        ++m_revision;
        emit revisionChanged();
    });
}

void GameModel::scheduleRevision() {
    if (m_revisionTimer.isActive()) return;
    constexpr qint64 minGap = 500;
    const qint64 since = m_sinceRevision.isValid() ? m_sinceRevision.elapsed() : minGap;
    m_revisionTimer.start(int(since >= minGap ? 0 : minGap - since));
}

int GameModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : int(m_games.size());
}

QVariant GameModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() >= m_games.size()) return {};
    const auto &g = m_games.at(index.row());
    switch (role) {
    case IdRole: return g.value("id");
    case ProviderRole: return g.value("provider");
    case TitleRole: return g.value("title");
    case PlatformRole: return g.value("platform");
    case InstalledRole: return g.value("installed");
    case InstallSizeRole: return g.value("installSize");
    case DownloadSizeRole: return g.value("downloadSize");
    case ArtRole: return g.value("art");
    case LastPlayedRole: return g.value("lastPlayed");
    case PlaytimeRole: return g.value("playtime");
    case AddedAtRole: return g.value("addedAt");
    case InstalledAtRole: return g.value("installedAt");
    case SortTitleRole: return g.value("sortTitle", g.value("title"));
    case GameRole: return g;
    }
    return {};
}

QHash<int, QByteArray> GameModel::roleNames() const {
    return {{IdRole, "gameId"}, {ProviderRole, "provider"}, {TitleRole, "title"},
            {PlatformRole, "platform"}, {InstalledRole, "installed"},
            {InstallSizeRole, "installSize"}, {DownloadSizeRole, "downloadSize"},
            {ArtRole, "art"}, {LastPlayedRole, "lastPlayed"}, {PlaytimeRole, "playtime"},
            {AddedAtRole, "addedAt"}, {InstalledAtRole, "installedAt"}, {SortTitleRole, "sortTitle"}, {GameRole, "game"}};
}

GameModel::SortKeys GameModel::keysOf(const QVariantMap &g) {
    static const QCollator collator;   // the locale's order, as QString::localeAwareCompare
    const auto num = [&](const char *key) { return g.value(QLatin1String(key)).toDouble(); };
    const QString title = g.value(QStringLiteral("sortTitle"), g.value(QStringLiteral("title"))).toString();
    return {collator.sortKey(title), num("lastPlayed"), num("addedAt"), num("installedAt"), num("playtime"),
            num("installSize"), num("downloadSize"), num("year"), num("rating")};
}

void GameModel::reset(const QJsonArray &games) {
    beginResetModel();
    m_games.clear();
    m_keys.clear();
    for (const auto &g : games) {
        m_games.append(g.toObject().toVariantMap());
        m_keys.append(keysOf(m_games.constLast()));
    }
    reindex();
    endResetModel();
    m_revisionTimer.stop();
    m_sinceRevision.restart();
    emit countChanged();
    ++m_revision;
    emit revisionChanged();
}

void GameModel::apply(const QJsonArray &changed, const QJsonArray &removed) {
    for (const auto &r : removed) {
        const auto id = r.toString();
        const int row = m_index.value(id, -1);
        if (row < 0) continue;
        beginRemoveRows({}, row, row);
        m_games.removeAt(row);
        m_keys.removeAt(row);
        reindex();
        endRemoveRows();
        emit gameChanged(id);
    }
    for (const auto &c : changed) {
        const auto game = c.toObject().toVariantMap();
        const auto id = game.value("id").toString();
        const int row = m_index.value(id, -1);
        if (row >= 0) {
            m_games[row] = game;
            m_keys[row] = keysOf(game);
            emit dataChanged(index(row), index(row));
        } else {
            const int at = int(m_games.size());
            beginInsertRows({}, at, at);
            m_games.append(game);
            m_keys.append(keysOf(game));
            m_index.insert(id, at);
            endInsertRows();
        }
        emit gameChanged(id);
    }
    if (!removed.isEmpty() || !changed.isEmpty()) scheduleRevision();
}

QVariantMap GameModel::get(const QString &id) const {
    const int row = m_index.value(id, -1);
    return row >= 0 ? m_games.at(row) : QVariantMap{};
}

QVariantMap GameModel::installedCounts() const {
    QHash<QString, int> counts;
    for (const auto &g : m_games) {
        if (!g.value("installed").toBool() || g.value("hidden").toBool() || g.value("tool").toBool()
            || !g.value("playsFor").toString().isEmpty()) continue;
        ++counts[QStringLiteral("provider:") + g.value("provider").toString()];
        const QString platform = g.value("platform").toString();
        if (!platform.isEmpty()) ++counts[QStringLiteral("platform:") + platform];
    }
    QVariantMap out;
    for (auto it = counts.cbegin(); it != counts.cend(); ++it) out.insert(it.key(), it.value());
    return out;
}

QVariantMap GameModel::availableCounts() const {
    QHash<QString, int> counts;
    for (const auto &g : m_games) {
        if (g.value("installed").toBool() || g.value("hidden").toBool() || g.value("tool").toBool()
            || !g.value("playsFor").toString().isEmpty()) continue;
        ++counts[QStringLiteral("provider:") + g.value("provider").toString()];
        const QString platform = g.value("platform").toString();
        if (!platform.isEmpty()) ++counts[QStringLiteral("platform:") + platform];
    }
    QVariantMap out;
    for (auto it = counts.cbegin(); it != counts.cend(); ++it) out.insert(it.key(), it.value());
    return out;
}

void GameModel::reindex() {
    m_index.clear();
    for (int i = 0; i < m_games.size(); ++i) m_index.insert(m_games[i].value("id").toString(), i);
}

// ---------------------------------------------------------------------------

// Groupings where a group of one says nothing: those games go to "other".
static bool foldsSingles(const QString &by) {
    return by == QLatin1String("series") || by == QLatin1String("developer");
}

GameFilter::GameFilter(QObject *parent) : QSortFilterProxyModel(parent) {
    setSourceModel(Backend::instance()->games());
    setDynamicSortFilter(true);
    sort(0);
    // A batch of N games is N row signals: answering each with a revision
    // re-ran every shelf's bindings N times per batch (3,234 RomM games at
    // once ran the shell out of memory). One signal per event-loop pass.
    const auto bump = [this] { queueBump(); };
    connect(this, &QAbstractItemModel::rowsInserted, this, bump);
    connect(this, &QAbstractItemModel::rowsRemoved, this, bump);
    connect(this, &QAbstractItemModel::rowsMoved, this, bump);
    connect(this, &QAbstractItemModel::modelReset, this, bump);
    connect(this, &QAbstractItemModel::layoutChanged, this, bump);
    connect(this, &QAbstractItemModel::dataChanged, this, bump);
    // "Other" depends on which series/developers have a single game.
    connect(Backend::instance()->games(), &GameModel::revisionChanged, this, [this] {
        if (m_groupKey == QLatin1String("other") && foldsSingles(m_groupBy)) refilter();
    });
}

void GameFilter::queueBump() {
    if (m_bumpQueued) return;
    m_bumpQueued = true;
    QMetaObject::invokeMethod(this, [this] {
        m_bumpQueued = false;
        emit countChanged();
        ++m_revision;
        emit revisionChanged();
    }, Qt::QueuedConnection);
}

void GameFilter::setProvider(const QString &p) { if (p != m_provider) { m_provider = p; refilter(); } }
void GameFilter::setPlatform(const QString &p) { if (p != m_platform) { m_platform = p; refilter(); } }
void GameFilter::setInstalledOnly(bool v) { if (v != m_installedOnly) { m_installedOnly = v; refilter(); } }
void GameFilter::setPlayedOnly(bool v) { if (v != m_playedOnly) { m_playedOnly = v; refilter(); } }
void GameFilter::setNotInstalledOnly(bool v) { if (v != m_notInstalledOnly) { m_notInstalledOnly = v; refilter(); } }
void GameFilter::setSort(const QString &v) { if (v != m_sort) { m_sort = v; invalidate(); emit changed(); } }
void GameFilter::setFavouritesOnly(bool v) { if (v != m_favouritesOnly) { m_favouritesOnly = v; refilter(); } }
void GameFilter::setHiddenOnly(bool v) { if (v != m_hiddenOnly) { m_hiddenOnly = v; refilter(); } }
void GameFilter::setGenre(const QString &v) { if (v != m_genre) { m_genre = v; refilter(); } }
void GameFilter::setGroupBy(const QString &v) { if (v != m_groupBy) { m_groupBy = v; refilter(); } }
void GameFilter::setGroupKey(const QString &v) { if (v != m_groupKey) { m_groupKey = v; refilter(); } }


QStringList GameFilter::groupKeys(const QVariantMap &g, const QString &by) {
    if (by == QLatin1String("source")) return {g.value("provider").toString()};
    if (by == QLatin1String("platform")) {
        // Store games (Flatpak's too) are all simply "PC".
        const QString p = g.value("platform").toString();
        const bool pc = p.isEmpty() || p == QLatin1String("windows") || p == QLatin1String("linux")
                        || p == QLatin1String("mac");
        return {pc ? QStringLiteral("pc") : p};
    }
    if (by == QLatin1String("genre")) return g.value("genres").toStringList();
    if (by == QLatin1String("players")) return g.value("modes").toStringList();
    if (by == QLatin1String("decade")) {
        const int year = g.value("year").toInt();
        return year > 0 ? QStringList{QString::number(year / 10 * 10) + QLatin1Char('s')} : QStringList{};
    }
    const QString v = g.value(by).toString().trimmed();   // series, developer
    return v.isEmpty() ? QStringList{} : QStringList{v};
}

void GameFilter::updateSmall() {
    m_small.clear();
    if (m_groupKey != QLatin1String("other") || !foldsSingles(m_groupBy)) return;
    for (const auto &group : groups(m_groupBy)) {
        const auto m = group.toMap();
        if (m.value("small").toBool()) m_small.insert(m.value("key").toString());
    }
}

QVariantList GameFilter::groups(const QString &by) const {
    QHash<QString, int> counts;
    int none = 0;
    auto *src = sourceModel();
    for (int r = 0; r < src->rowCount(); ++r) {
        const auto g = src->index(r, 0).data(GameModel::GameRole).toMap();
        if (!accepts(g, false, true)) continue;
        const QStringList keys = groupKeys(g, by);
        if (keys.isEmpty()) ++none;
        for (const auto &k : keys) ++counts[k];
    }
    QStringList keys = counts.keys();
    // Single-game series and developers make a row each only while there are
    // few of them; in a big catalogue they go together under "other".
    const bool fold = foldsSingles(by) && keys.size() > 15;
    QVariantList out;
    QStringList small;
    if (fold) {
        for (const auto &k : keys) if (counts[k] < 2) { small.append(k); none += 1; }
        keys.removeIf([&](const QString &k) { return counts[k] < 2; });
    }
    if (by == QLatin1String("decade")) {
        std::sort(keys.begin(), keys.end(), std::greater<QString>());   // newest first
    } else if (by == QLatin1String("players")) {
        static const QStringList order = {"Single player", "Multiplayer", "Co-op", "Split screen",
                                          "Online (MMO)", "Battle royale"};
        std::sort(keys.begin(), keys.end(), [&](const QString &a, const QString &b) {
            const int ia = order.indexOf(a), ib = order.indexOf(b);
            return (ia < 0 ? 99 : ia) != (ib < 0 ? 99 : ib) ? (ia < 0 ? 99 : ia) < (ib < 0 ? 99 : ib) : a < b;
        });
    } else if (fold) {
        std::sort(keys.begin(), keys.end(), [](const QString &a, const QString &b) {
            return QString::localeAwareCompare(a, b) < 0; });   // many groups: A to Z
    } else {
        std::sort(keys.begin(), keys.end(), [&](const QString &a, const QString &b) {
            return counts[a] != counts[b] ? counts[a] > counts[b] : QString::localeAwareCompare(a, b) < 0; });
    }
    for (const auto &k : keys) out.append(QVariantMap{{"key", k}, {"count", counts[k]}});
    for (const auto &k : small) out.append(QVariantMap{{"key", k}, {"count", counts[k]}, {"small", true}});
    if (none) out.append(QVariantMap{{"key", QStringLiteral("other")}, {"count", none}});
    return out;
}

// Case- and accent-free, so "pokemon" finds "Pokémon".
static QString folded(const QString &text) {
    QString out;
    for (const QChar c : text.normalized(QString::NormalizationForm_D))
        if (c.category() != QChar::Mark_NonSpacing) out.append(c.toCaseFolded());
    return out;
}

void GameFilter::setSearch(const QString &v) {
    if (v == m_search) return;
    m_search = v;
    m_words = folded(v).split(QLatin1Char(' '), Qt::SkipEmptyParts);
    refilter();
}

QString GameFilter::letterOf(const QString &title) {
    QString t = folded(title.trimmed());
    const QChar c = t.isEmpty() ? QChar() : t.at(0).toUpper();
    return (c >= QLatin1Char('A') && c <= QLatin1Char('Z')) ? QString(c) : QStringLiteral("#");
}

void GameFilter::refilter() {
    updateSmall();
    beginFilterChange();
    endFilterChange(QSortFilterProxyModel::Direction::Rows);
    emit changed();
    emit countChanged();
}

QVariantMap GameFilter::get(int row) const {
    if (row < 0 || row >= rowCount()) return {};
    return data(index(row, 0), GameModel::GameRole).toMap();
}

QStringList GameFilter::ids() const {
    QStringList out;
    const int n = rowCount();
    out.reserve(n);
    for (int r = 0; r < n; ++r) out.append(data(index(r, 0), GameModel::IdRole).toString());
    return out;
}

bool GameFilter::filterAcceptsRow(int row, const QModelIndex &parent) const {
    const auto idx = sourceModel()->index(row, 0, parent);
    return accepts(idx.data(GameModel::GameRole).toMap(), false);
}

bool GameFilter::accepts(const QVariantMap &g, bool ignoreGenre, bool ignoreGroup) const {
    if (!m_provider.isEmpty() && g.value("provider").toString() != m_provider) return false;
    if (!m_platform.isEmpty() && g.value("platform").toString() != m_platform) return false;
    if (g.value("tool").toBool()) return false;   // e.g. Lossless Scaling: used by the console, not played
    // A PC port or recompilation is a way to play a game: under that game,
    // on its page ("Play with"). Only a port whose game has no entry of its
    // own (a newer console's, sent to it) stands for the game itself.
    if (!g.value("playsFor").toString().isEmpty()) return false;
    if (g.value("hidden").toBool() != m_hiddenOnly) return false;
    const bool installed = g.value("installed").toBool();
    if (m_installedOnly && !installed) return false;
    if (m_notInstalledOnly && installed) return false;
    if (m_playedOnly && g.value("lastPlayed").toDouble() <= 0) return false;
    if (m_favouritesOnly && !g.value("favourite").toBool()) return false;
    if (!ignoreGenre && !m_genre.isEmpty() && !g.value("genres").toStringList().contains(m_genre)) return false;
    if (!ignoreGroup && !m_groupBy.isEmpty() && !m_groupKey.isEmpty()) {
        const QStringList keys = groupKeys(g, m_groupBy);
        if (m_groupKey == QLatin1String("other")) {
            if (!keys.isEmpty() && !(keys.size() == 1 && m_small.contains(keys.first()))) return false;
        } else if (!keys.contains(m_groupKey)) {
            return false;
        }
    }
    if (!m_words.isEmpty()) {
        const QString title = folded(g.value("title").toString());
        for (const auto &w : m_words)
            if (!title.contains(w)) return false;
    }
    return true;
}

QStringList GameFilter::genres() const {
    QMap<QString, int> counts;
    auto *src = sourceModel();
    for (int r = 0; r < src->rowCount(); ++r) {
        const auto g = src->index(r, 0).data(GameModel::GameRole).toMap();
        if (!accepts(g, true)) continue;
        for (const auto &genre : g.value("genres").toStringList()) ++counts[genre];
    }
    QStringList out = counts.keys();
    std::stable_sort(out.begin(), out.end(), [&](const QString &a, const QString &b) { return counts[a] > counts[b]; });
    return out;
}

QVariantList GameFilter::letters() const {
    QVariantList out;
    QString last;
    for (int r = 0; r < rowCount(); ++r) {
        const QString l = letterOf(data(index(r, 0), GameModel::SortTitleRole).toString());
        if (l != last) {
            out.append(QVariantMap{{"letter", l}, {"row", r}});
            last = l;
        }
    }
    return out;
}

bool GameFilter::lessThan(const QModelIndex &l, const QModelIndex &r) const {
    // The source is always the games (GameModel): its keys, not its maps.
    const auto *games = static_cast<const GameModel *>(sourceModel());
    const GameModel::SortKeys &a = games->sortKeys(l.row()), &b = games->sortKeys(r.row());
    // Every order but title puts the biggest/newest first and falls back to title.
    const auto number = [&](const GameModel::SortKeys &k) -> double {
        if (m_sort == QLatin1String("recent")) return k.lastPlayed;
        if (m_sort == QLatin1String("added")) return k.addedAt;
        if (m_sort == QLatin1String("installed")) return k.installedAt > 0 ? k.installedAt : k.addedAt;
        if (m_sort == QLatin1String("playtime")) return k.playtime;
        if (m_sort == QLatin1String("size")) return k.installSize > 0 ? k.installSize : k.downloadSize;
        if (m_sort == QLatin1String("year")) return k.year;
        if (m_sort == QLatin1String("rating")) return k.rating;
        return 0;
    };
    if (m_sort != QLatin1String("title")) {
        const double x = number(a), y = number(b);
        if (x != y) return x > y;
    }
    return a.title.compare(b.title) < 0;
}
