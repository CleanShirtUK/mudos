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

QVariantMap GameModel::overview(bool installed) const {
    constexpr int kept = 8;
    struct Pick { double score; int row; };
    struct Group { int count = 0; QList<Pick> best; };
    QHash<QString, Group> groups;
    // Best first; a game without a cover is counted, not shown.
    const auto add = [&](const QString &key, int row, double score, bool covered) {
        Group &g = groups[key];
        ++g.count;
        if (!covered || (g.best.size() == kept && score <= g.best.constLast().score)) return;
        int at = int(g.best.size());
        while (at > 0 && g.best.at(at - 1).score < score) --at;
        g.best.insert(at, {score, row});
        if (g.best.size() > kept) g.best.removeLast();
    };
    for (int row = 0; row < m_games.size(); ++row) {
        const QVariantMap &g = m_games.at(row);
        if (g.value("installed").toBool() != installed || g.value("hidden").toBool() || g.value("tool").toBool()
            || !g.value("playsFor").toString().isEmpty()) continue;
        const SortKeys &k = m_keys.at(row);
        const bool covered = !g.value("art").toMap().value("cover").toString().isEmpty();
        // What stands for a group: the games played last, else the best rated.
        const double score = k.lastPlayed > 0 ? 1000 + k.lastPlayed : k.rating;
        const double added = installed && k.installedAt > 0 ? k.installedAt : k.addedAt;
        add(QStringLiteral("all"), row, score, covered);
        add(QStringLiteral("provider:") + g.value("provider").toString(), row, score, covered);
        const QString platform = g.value("platform").toString();
        if (!platform.isEmpty()) add(QStringLiteral("platform:") + platform, row, score, covered);
        if (g.value("favourite").toBool()) add(QStringLiteral("favourites"), row, score, covered);
        if (added > 0) add(QStringLiteral("recent"), row, added, covered);
        if (k.lastPlayed > 0) add(QStringLiteral("played"), row, k.lastPlayed, covered);
        else add(QStringLiteral("unplayed"), row, k.rating, covered);
        if (k.rating >= 80) add(QStringLiteral("rated"), row, k.rating, covered);
        for (const auto &genre : g.value("genres").toStringList()) add(QStringLiteral("genre:") + genre, row, score, covered);
        for (const auto &mode : g.value("modes").toStringList()) add(QStringLiteral("mode:") + mode, row, score, covered);
    }
    QVariantMap out;
    for (auto it = groups.cbegin(); it != groups.cend(); ++it) {
        QVariantList items;
        for (const Pick &p : it->best) {
            const QVariantMap &g = m_games.at(p.row);
            QVariantMap item{{"score", p.score}};
            for (const char *key : {"id", "title", "provider", "platform", "art", "installed", "playtime", "lastPlayed", "rating"})
                item.insert(QLatin1String(key), g.value(QLatin1String(key)));
            items.append(item);
        }
        out.insert(it.key(), QVariantMap{{"count", it->count}, {"items", items}});
    }
    return out;
}

void GameModel::reindex() {
    m_index.clear();
    for (int i = 0; i < m_games.size(); ++i) m_index.insert(m_games[i].value("id").toString(), i);
}

// ---------------------------------------------------------------------------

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
void GameFilter::setPlatforms(const QStringList &p) { if (p != m_platforms) { m_platforms = p; refilter(); } }
void GameFilter::setInstalledOnly(bool v) { if (v != m_installedOnly) { m_installedOnly = v; refilter(); } }
void GameFilter::setPlayedOnly(bool v) { if (v != m_playedOnly) { m_playedOnly = v; refilter(); } }
void GameFilter::setUnplayedOnly(bool v) { if (v != m_unplayedOnly) { m_unplayedOnly = v; refilter(); } }
void GameFilter::setMinRating(int v) { if (v != m_minRating) { m_minRating = v; refilter(); } }
void GameFilter::setNotInstalledOnly(bool v) { if (v != m_notInstalledOnly) { m_notInstalledOnly = v; refilter(); } }
void GameFilter::setSort(const QString &v) { if (v != m_sort) { m_sort = v; invalidate(); emit changed(); } }
void GameFilter::setFavouritesOnly(bool v) { if (v != m_favouritesOnly) { m_favouritesOnly = v; refilter(); } }
void GameFilter::setHiddenOnly(bool v) { if (v != m_hiddenOnly) { m_hiddenOnly = v; refilter(); } }
void GameFilter::setGenre(const QString &v) { if (v != m_genre) { m_genre = v; refilter(); } }

void GameFilter::setMode(const QString &v) { if (v != m_mode) { m_mode = v; refilter(); } }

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

bool GameFilter::accepts(const QVariantMap &g, bool ignoreGenre) const {
    if (!m_provider.isEmpty() && g.value("provider").toString() != m_provider) return false;
    if (!m_platform.isEmpty() && g.value("platform").toString() != m_platform) return false;
    if (!m_platforms.isEmpty() && !m_platforms.contains(g.value("platform").toString())) return false;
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
    if (m_unplayedOnly && g.value("lastPlayed").toDouble() > 0) return false;
    if (m_minRating > 0 && g.value("rating").toDouble() < m_minRating) return false;
    if (m_favouritesOnly && !g.value("favourite").toBool()) return false;
    if (!ignoreGenre && !m_genre.isEmpty() && !g.value("genres").toStringList().contains(m_genre)) return false;
    if (!m_mode.isEmpty() && !g.value("modes").toStringList().contains(m_mode)) return false;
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
