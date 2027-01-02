#pragma once

#include <QMutex>
#include <QNetworkCookie>
#include <QObject>
#include <QPointer>
#include <QQmlEngine>
#include <QSet>
#include <QStringList>
#include <QTimer>
#include <QUrl>
#include <QVariantMap>
#include <QWebEngineUrlRequestInterceptor>

class QQuickWebEngineProfile;
class QWebEngineCookieStore;

// Extra HTTP headers for one page: added to the top-level request for `url`
// in `profile`'s views, and to nothing else (not its images or scripts, not
// the pages it goes on to). A sign-in page some backends host here needs
// them (Microsoft's, for Xbox); a plain web view cannot set request headers.
class RequestHeaders : public QWebEngineUrlRequestInterceptor
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QObject *profile READ profile WRITE setProfile NOTIFY profileChanged)
    Q_PROPERTY(QUrl url READ url WRITE setUrl NOTIFY urlChanged)
    Q_PROPERTY(QVariantMap headers READ headers WRITE setHeaders NOTIFY headersChanged)

public:
    explicit RequestHeaders(QObject *parent = nullptr);
    ~RequestHeaders() override;

    QObject *profile() const;
    void setProfile(QObject *profile);
    QUrl url() const;
    void setUrl(const QUrl &url);
    QVariantMap headers() const;
    void setHeaders(const QVariantMap &headers);

    void interceptRequest(QWebEngineUrlRequestInfo &info) override;

signals:
    void profileChanged();
    void urlChanged();
    void headersChanged();

private:
    QPointer<QQuickWebEngineProfile> m_profile;
    mutable QMutex m_lock;      // the page's requests may be seen off the UI thread
    QUrl m_url;
    QVariantMap m_headers;
};

// Watches a WebEngine profile's cookie store for specific HttpOnly session
// cookies (e.g. EA's `remid`/`sid`) when Chromium blocks a non-HTTP OAuth
// redirect like `qrc:///`.
class CookieCapture : public QObject
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QObject *profile READ profile WRITE setProfile NOTIFY profileChanged)
    Q_PROPERTY(QString domain READ domain WRITE setDomain NOTIFY domainChanged)
    Q_PROPERTY(QStringList names READ names WRITE setNames NOTIFY namesChanged)
    Q_PROPERTY(QVariantMap cookies READ cookies NOTIFY cookiesChanged)

public:
    explicit CookieCapture(QObject *parent = nullptr);
    ~CookieCapture() override;

    QObject *profile() const;
    void setProfile(QObject *profile);
    QString domain() const;
    void setDomain(const QString &domain);
    QStringList names() const;
    void setNames(const QStringList &names);
    QVariantMap cookies() const;

signals:
    void profileChanged();
    void domainChanged();
    void namesChanged();
    void cookiesChanged();

private:
    bool matches(const QNetworkCookie &cookie) const;
    void onCookieAdded(const QNetworkCookie &cookie);
    void onCookieRemoved(const QNetworkCookie &cookie);

    QPointer<QQuickWebEngineProfile> m_profile;
    QPointer<QWebEngineCookieStore> m_store;
    QString m_domain;
    QStringList m_names;
    QVariantMap m_cookies;
};

// Signs web pages out: of some sites, or of everything. The cookies go at
// once; what pages stored besides them is in files the running browser holds,
// so clear() leaves a mark and finishClearing() removes them at the next start.
class WebCookies : public QObject
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QObject *profile READ profile WRITE setProfile NOTIFY profileChanged)

public:
    explicit WebCookies(QObject *parent = nullptr);

    QObject *profile() const;
    void setProfile(QObject *profile);
    // A site is a domain, with everything under it.
    Q_INVOKABLE void forget(const QStringList &sites);
    Q_INVOKABLE void clear();
    static void finishClearing();      // before any web page is made
    static bool under(QString domain, QString site);

signals:
    void profileChanged();
    void forgotten(const QStringList &sites);

private:
    void onCookie(const QNetworkCookie &cookie);

    QPointer<QQuickWebEngineProfile> m_profile;
    QPointer<QWebEngineCookieStore> m_store;
    QSet<QString> m_sites;      // being forgotten now
    QTimer m_done;
};
