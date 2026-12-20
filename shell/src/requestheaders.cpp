#include "requestheaders.h"

#include <QtWebEngineCore/QWebEngineCookieStore>
#include <QtWebEngineQuick/QQuickWebEngineProfile>

RequestHeaders::RequestHeaders(QObject *parent) : QWebEngineUrlRequestInterceptor(parent) {}

RequestHeaders::~RequestHeaders()
{
    if (m_profile) m_profile->setUrlRequestInterceptor(nullptr);
}

QObject *RequestHeaders::profile() const { return m_profile; }

void RequestHeaders::setProfile(QObject *profile)
{
    auto *p = qobject_cast<QQuickWebEngineProfile *>(profile);
    if (p == m_profile) return;
    if (m_profile) m_profile->setUrlRequestInterceptor(nullptr);
    m_profile = p;
    if (m_profile) m_profile->setUrlRequestInterceptor(this);
    emit profileChanged();
}

QUrl RequestHeaders::url() const
{
    QMutexLocker locked(&m_lock);
    return m_url;
}

void RequestHeaders::setUrl(const QUrl &url)
{
    {
        QMutexLocker locked(&m_lock);
        if (url == m_url) return;
        m_url = url;
    }
    emit urlChanged();
}

QVariantMap RequestHeaders::headers() const
{
    QMutexLocker locked(&m_lock);
    return m_headers;
}

void RequestHeaders::setHeaders(const QVariantMap &headers)
{
    {
        QMutexLocker locked(&m_lock);
        m_headers = headers;
    }
    emit headersChanged();
}

void RequestHeaders::interceptRequest(QWebEngineUrlRequestInfo &info)
{
    if (info.resourceType() != QWebEngineUrlRequestInfo::ResourceTypeMainFrame) return;
    QMutexLocker locked(&m_lock);
    if (m_url.isEmpty() || info.requestUrl() != m_url) return;
    for (auto it = m_headers.cbegin(); it != m_headers.cend(); ++it)
        info.setHttpHeader(it.key().toUtf8(), it.value().toString().toUtf8());
}

CookieCapture::CookieCapture(QObject *parent) : QObject(parent) {}

CookieCapture::~CookieCapture()
{
    if (m_store) disconnect(m_store, nullptr, this, nullptr);
}

QObject *CookieCapture::profile() const { return m_profile; }

void CookieCapture::setProfile(QObject *profile)
{
    auto *p = qobject_cast<QQuickWebEngineProfile *>(profile);
    if (p == m_profile) return;
    if (m_store) {
        disconnect(m_store, nullptr, this, nullptr);
        m_store = nullptr;
    }
    const bool hadCookies = !m_cookies.isEmpty();
    m_cookies.clear();
    m_profile = p;
    m_store = m_profile ? m_profile->cookieStore() : nullptr;
    if (m_store) {
        connect(m_store, &QWebEngineCookieStore::cookieAdded, this, &CookieCapture::onCookieAdded);
        connect(m_store, &QWebEngineCookieStore::cookieRemoved, this, &CookieCapture::onCookieRemoved);
        m_store->loadAllCookies();
    }
    emit profileChanged();
    if (hadCookies) emit cookiesChanged();
}

QString CookieCapture::domain() const { return m_domain; }

void CookieCapture::setDomain(const QString &domain)
{
    if (domain == m_domain) return;
    const bool hadCookies = !m_cookies.isEmpty();
    m_cookies.clear();
    m_domain = domain;
    emit domainChanged();
    if (hadCookies) emit cookiesChanged();
    if (m_store) m_store->loadAllCookies();
}

QStringList CookieCapture::names() const { return m_names; }

void CookieCapture::setNames(const QStringList &names)
{
    if (names == m_names) return;
    const bool hadCookies = !m_cookies.isEmpty();
    m_cookies.clear();
    m_names = names;
    emit namesChanged();
    if (hadCookies) emit cookiesChanged();
    if (m_store) m_store->loadAllCookies();
}

QVariantMap CookieCapture::cookies() const { return m_cookies; }

bool CookieCapture::matches(const QNetworkCookie &cookie) const
{
    if (m_domain.isEmpty() || m_names.isEmpty()) return false;
    QString target = m_domain.toLower();
    while (target.startsWith('.')) target.remove(0, 1);
    QString cookieDomain = cookie.domain().toLower();
    while (cookieDomain.startsWith('.')) cookieDomain.remove(0, 1);
    if (cookieDomain != target && !cookieDomain.endsWith('.' + target)) return false;
    return m_names.contains(QString::fromUtf8(cookie.name()));
}

void CookieCapture::onCookieAdded(const QNetworkCookie &cookie)
{
    if (!matches(cookie) || cookie.value().isEmpty()) return;
    const QString key = QString::fromUtf8(cookie.name());
    const QString val = QString::fromUtf8(cookie.value());
    if (m_cookies.value(key).toString() == val) return;
    m_cookies.insert(key, val);
    emit cookiesChanged();
}

void CookieCapture::onCookieRemoved(const QNetworkCookie &cookie)
{
    if (!matches(cookie)) return;
    const QString key = QString::fromUtf8(cookie.name());
    const QString val = QString::fromUtf8(cookie.value());
    if (!m_cookies.contains(key)) return;
    if (!val.isEmpty() && m_cookies.value(key).toString() != val) return;
    m_cookies.remove(key);
    emit cookiesChanged();
}
