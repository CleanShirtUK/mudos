#include "gamemodel.h"
#include "backend.h"

#include <QJsonObject>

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
    case GameRole: return g;
    }
    return {};
}

QHash<int, QByteArray> GameModel::roleNames() const {
    return {{IdRole, "gameId"}, {ProviderRole, "provider"}, {TitleRole, "title"},
            {PlatformRole, "platform"}, {InstalledRole, "installed"},
            {InstallSizeRole, "installSize"}, {DownloadSizeRole, "downloadSize"},
            {ArtRole, "art"}, {LastPlayedRole, "lastPlayed"}, {PlaytimeRole, "playtime"},
            {AddedAtRole, "addedAt"}, {GameRole, "game"}};
}

void GameModel::reset(const QJsonArray &games) {
    beginResetModel();
    m_games.clear();
    for (const auto &g : games) m_games.append(g.toObject().toVariantMap());
    reindex();
    endResetModel();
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
            emit dataChanged(index(row), index(row));
        } else {
            const int at = int(m_games.size());
            beginInsertRows({}, at, at);
            m_games.append(game);
            m_index.insert(id, at);
            endInsertRows();
        }
        emit gameChanged(id);
    }
    if (!removed.isEmpty() || !changed.isEmpty()) {
        emit countChanged();
        ++m_revision;
        emit revisionChanged();
    }
}

QVariantMap GameModel::get(const QString &id) const {
    const int row = m_index.value(id, -1);
    return row >= 0 ? m_games.at(row) : QVariantMap{};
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
    connect(this, &QAbstractItemModel::rowsInserted, this, &GameFilter::countChanged);
    connect(this, &QAbstractItemModel::rowsRemoved, this, &GameFilter::countChanged);
    connect(this, &QAbstractItemModel::modelReset, this, &GameFilter::countChanged);
    connect(this, &QAbstractItemModel::layoutChanged, this, &GameFilter::countChanged);
    const auto bump = [this] { ++m_revision; emit revisionChanged(); };
    connect(this, &QAbstractItemModel::rowsInserted, this, bump);
    connect(this, &QAbstractItemModel::rowsRemoved, this, bump);
    connect(this, &QAbstractItemModel::rowsMoved, this, bump);
    connect(this, &QAbstractItemModel::modelReset, this, bump);
    connect(this, &QAbstractItemModel::layoutChanged, this, bump);
    connect(this, &QAbstractItemModel::dataChanged, this, bump);
}

void GameFilter::setProvider(const QString &p) { if (p != m_provider) { m_provider = p; refilter(); } }
void GameFilter::setPlatform(const QString &p) { if (p != m_platform) { m_platform = p; refilter(); } }
void GameFilter::setInstalledOnly(bool v) { if (v != m_installedOnly) { m_installedOnly = v; refilter(); } }
void GameFilter::setPlayedOnly(bool v) { if (v != m_playedOnly) { m_playedOnly = v; refilter(); } }
void GameFilter::setNotInstalledOnly(bool v) { if (v != m_notInstalledOnly) { m_notInstalledOnly = v; refilter(); } }
void GameFilter::setSort(const QString &v) { if (v != m_sort) { m_sort = v; invalidate(); emit changed(); } }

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

bool GameFilter::filterAcceptsRow(int row, const QModelIndex &parent) const {
    const auto idx = sourceModel()->index(row, 0, parent);
    if (!m_provider.isEmpty() && idx.data(GameModel::ProviderRole).toString() != m_provider) return false;
    if (!m_platform.isEmpty() && idx.data(GameModel::PlatformRole).toString() != m_platform) return false;
    const bool installed = idx.data(GameModel::InstalledRole).toBool();
    if (m_installedOnly && !installed) return false;
    if (m_notInstalledOnly && installed) return false;
    if (m_playedOnly && idx.data(GameModel::LastPlayedRole).toDouble() <= 0) return false;
    return true;
}

bool GameFilter::lessThan(const QModelIndex &l, const QModelIndex &r) const {
    if (m_sort == QLatin1String("recent")) {
        const double a = l.data(GameModel::LastPlayedRole).toDouble();
        const double b = r.data(GameModel::LastPlayedRole).toDouble();
        if (a != b) return a > b;
    }
    return QString::localeAwareCompare(l.data(GameModel::TitleRole).toString(),
                                       r.data(GameModel::TitleRole).toString()) < 0;
}
