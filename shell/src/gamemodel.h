#pragma once

#include <QAbstractListModel>
#include <QCollatorSortKey>
#include <QElapsedTimer>
#include <QJsonArray>
#include <QQmlEngine>
#include <QSet>
#include <QSortFilterProxyModel>
#include <QTimer>

// Every game across providers, kept in sync by daemon notifications.
class GameModel : public QAbstractListModel {
    Q_OBJECT
    QML_ELEMENT
    QML_UNCREATABLE("provided by Backend.games")
    Q_PROPERTY(int count READ rowCount NOTIFY countChanged)
    Q_PROPERTY(int revision READ revision NOTIFY revisionChanged)

public:
    enum Role {
        IdRole = Qt::UserRole + 1, ProviderRole, TitleRole, PlatformRole, InstalledRole,
        InstallSizeRole, DownloadSizeRole, ArtRole, LastPlayedRole, PlaytimeRole, AddedAtRole,
        InstalledAtRole, GameRole, SortTitleRole
    };
    explicit GameModel(QObject *parent = nullptr);

    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role) const override;
    QHash<int, QByteArray> roleNames() const override;

    void reset(const QJsonArray &games);
    void apply(const QJsonArray &changed, const QJsonArray &removed);
    Q_INVOKABLE QVariantMap get(const QString &id) const;
    // Installed, visible games per source: {"provider:<id>": n, "platform:<id>": n}.
    Q_INVOKABLE QVariantMap installedCounts() const;
    // Visible games not yet installed, per source (same keys): what
    // Available's shelves would list. A source missing here has nothing left.
    Q_INVOKABLE QVariantMap availableCounts() const;
    // Everything the front page of the Library (installed) or Ready to
    // install (not installed) shows, in one pass over the games: per group,
    // {count, items: up to eight of its games with a cover, best first}.
    // Groups: "all", "favourites", "recent" (newest first), "unplayed",
    // "rated" (80 and up), "played" (last played first), "platform:<id>",
    // "provider:<id>" and "genre:<name>". Items are
    // {id, title, provider, platform, art, installed, playtime, lastPlayed,
    // rating, score}.
    Q_INVOKABLE QVariantMap overview(bool installed) const;

    int revision() const { return m_revision; }

    // What GameFilter sorts by, worked out once per game as it arrives. A
    // sort compares N log N pairs (about 94,000 for 4,000 games), and reading
    // each value from the game's map by name held a chip change ~230 ms.
    struct SortKeys {
        QCollatorSortKey title;   // sortTitle, else title, collated for the locale
        double lastPlayed, addedAt, installedAt, playtime, installSize, downloadSize, year, rating;
    };
    const SortKeys &sortKeys(int row) const { return m_keys.at(row); }

signals:
    void countChanged();
    void gameChanged(const QString &id);
    void revisionChanged();

private:
    QList<QVariantMap> m_games;
    QList<SortKeys> m_keys;   // row for row with m_games
    static SortKeys keysOf(const QVariantMap &game);
    QHash<QString, int> m_index;
    void reindex();
    int m_revision = 0;
    // Bursts of library.changed (a store's catalogue, an artwork pass) bump
    // the revision at most twice a second: every bump re-runs QML bindings
    // across the shelves, and once per batch ran the shell out of memory.
    QTimer m_revisionTimer;
    QElapsedTimer m_sinceRevision;
    void scheduleRevision();
};

// A filtered, sorted view of the games for one shelf or grid.
class GameFilter : public QSortFilterProxyModel {
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QString provider READ provider WRITE setProvider NOTIFY changed)
    // An emulated system (e.g. "psx"): games for it from every provider.
    Q_PROPERTY(QString platform READ platform WRITE setPlatform NOTIFY changed)
    // Any of these systems (a kind of machine); empty: every one.
    Q_PROPERTY(QStringList platforms READ platforms WRITE setPlatforms NOTIFY changed)
    Q_PROPERTY(bool installedOnly MEMBER m_installedOnly WRITE setInstalledOnly NOTIFY changed)
    Q_PROPERTY(bool playedOnly MEMBER m_playedOnly WRITE setPlayedOnly NOTIFY changed)
    Q_PROPERTY(bool unplayedOnly MEMBER m_unplayedOnly WRITE setUnplayedOnly NOTIFY changed)
    // Only games rated this high or higher; 0: any.
    Q_PROPERTY(int minRating MEMBER m_minRating WRITE setMinRating NOTIFY changed)
    Q_PROPERTY(bool notInstalledOnly MEMBER m_notInstalledOnly WRITE setNotInstalledOnly NOTIFY changed)
    // "title" | "recent" | "added" | "size" | "playtime" | "year" | "rating"
    Q_PROPERTY(QString sort MEMBER m_sort WRITE setSort NOTIFY changed)
    Q_PROPERTY(bool favouritesOnly MEMBER m_favouritesOnly WRITE setFavouritesOnly NOTIFY changed)
    // Hidden games are left out, unless this asks for only them.
    Q_PROPERTY(bool hiddenOnly MEMBER m_hiddenOnly WRITE setHiddenOnly NOTIFY changed)
    Q_PROPERTY(QString genre MEMBER m_genre WRITE setGenre NOTIFY changed)
    // How it is played ("Split screen", as metadata.MODES names it).
    Q_PROPERTY(QString mode MEMBER m_mode WRITE setMode NOTIFY changed)
    // Words that must all appear in the title (case and accents ignored).
    Q_PROPERTY(QString search MEMBER m_search WRITE setSearch NOTIFY changed)
    Q_PROPERTY(int count READ rowCount NOTIFY countChanged)
    // Bumps on any change, so bindings that call get() re-evaluate.
    Q_PROPERTY(int revision READ revision NOTIFY revisionChanged)

public:
    explicit GameFilter(QObject *parent = nullptr);

    QString provider() const { return m_provider; }
    void setProvider(const QString &p);
    QString platform() const { return m_platform; }
    void setPlatform(const QString &p);
    QStringList platforms() const { return m_platforms; }
    void setPlatforms(const QStringList &p);
    void setInstalledOnly(bool v);
    void setMode(const QString &v);
    void setPlayedOnly(bool v);
    void setUnplayedOnly(bool v);
    void setMinRating(int v);
    void setNotInstalledOnly(bool v);
    void setSort(const QString &v);
    void setFavouritesOnly(bool v);
    void setHiddenOnly(bool v);
    void setGenre(const QString &v);
    void setSearch(const QString &v);
    Q_INVOKABLE QVariantMap get(int row) const;
    // Its games' ids in order: views key their delegates by them (Ui.syncKeys)
    // so a change in the library moves cards rather than rebuilding them.
    Q_INVOKABLE QStringList ids() const;
    // Genres of the games this view would show with any genre, most common first.
    Q_INVOKABLE QStringList genres() const;
    // Jumping through a long, title-sorted list: each first letter ("#" for
    // digits and symbols) and the row it starts at.
    Q_INVOKABLE QVariantList letters() const;
    static QString letterOf(const QString &title);
    int revision() const { return m_revision; }

signals:
    void changed();
    void countChanged();
    void revisionChanged();

protected:
    bool filterAcceptsRow(int row, const QModelIndex &parent) const override;
    bool lessThan(const QModelIndex &l, const QModelIndex &r) const override;

private:
    void refilter();
    QString m_provider;
    QString m_platform;
    QStringList m_platforms;
    bool m_installedOnly = false;
    bool m_playedOnly = false;
    bool m_unplayedOnly = false;
    int m_minRating = 0;
    bool m_notInstalledOnly = false;
    QString m_sort = QStringLiteral("title");
    bool m_favouritesOnly = false;
    bool m_hiddenOnly = false;
    QString m_genre;
    QString m_mode;
    QString m_search;
    QStringList m_words;
    bool accepts(const QVariantMap &game, bool ignoreGenre) const;
    int m_revision = 0;
    bool m_bumpQueued = false;   // one revision/count signal per event-loop pass
    void queueBump();
};
