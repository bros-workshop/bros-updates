// For tests only. Loaded ahead of Qt's off-screen platform, which keeps quiet by itself. Two jobs:
// give the page Qt's own AT-SPI bridge, the one Wayland windows use, so it can be heard with no window open;
// and list what the bus can't show: things a person can press or read that never got on it.
#include <QtCore/QCoreApplication>
#include <QtCore/QFile>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtCore/QTimer>
#include <QtGui/QGuiApplication>
#include <QtGui/qpa/qplatformintegration.h>
#include <QtGui/private/qspiaccessiblebridge_p.h>
#include <QtQml/private/qqmldata_p.h>
#include <QtQuick/QQuickWindow>
#include <QtQuick/private/qquickaccessibleattached_p.h>
#include <QtQuick/private/qquickitem_p.h>
#include <QtQuick/private/qquickpointerhandler_p.h>
#include <cstdlib>

namespace {
struct Said { bool named = false, pressed = false, tab = false; };

QString where(const QObject *thing)
{
    for (; thing; thing = thing->parent())
        if (const auto *data = QQmlData::get(thing); data && data->outerContext)
            return data->outerContext->url().fileName() + u':' + QString::number(data->lineNumber);
    return {};
}

void look(QQuickItem *item, Said up, bool ignored, QJsonArray &out)
{
    if (!item->isVisible() || item->opacity() < .02) return;
    auto *own = QQuickItemPrivate::get(item);
    const QRectF spot = item->mapRectToScene(QRectF(0, 0, item->width(), item->height()));
    auto *said = qobject_cast<QQuickAccessibleAttached *>(qmlAttachedPropertiesObject<QQuickAccessibleAttached>(item, false));
    if (said) ignored = ignored || said->ignored();
    if (own->isAccessible && (!said || !said->ignored())) {
        const auto role = own->effectiveAccessibleRole();
        up.named = up.named || !(said ? said->name() : QString()).isEmpty() || role == QAccessible::EditableText;
        up.pressed = up.pressed || (role != QAccessible::NoRole && role != QAccessible::StaticText &&
                                    role != QAccessible::Grouping && role != QAccessible::Pane && role != QAccessible::Heading);
    }
    up.tab = up.tab || item->activeFocusOnTab();
    const char *kind = nullptr;
    const bool inside = spot.intersects(QRectF(QPointF(), item->window()->size())) && spot.width() > 2 && spot.height() > 2;
    if (inside && !ignored && item->isEnabled() && item->property("enabled").toBool()) {
        bool taps = item->inherits("QQuickMouseArea") && item->acceptedMouseButtons();
        if (own->extra.isAllocated())
            for (auto *handler : own->extra->pointerHandlers)
                taps = taps || (handler->inherits("QQuickTapHandler") && handler->enabled());
        if ((taps || item->activeFocusOnTab()) && !up.pressed) kind = "press";
        else if (taps && !up.tab && !item->activeFocusOnTab()) kind = "mouse";
    }
    if (!kind && inside && !ignored && !up.named && item->inherits("QQuickText")) {
        const QString text = item->property("text").toString();
        for (const QChar c : text) if (c.isLetterOrNumber()) { kind = "text"; break; }
    }
    if (kind)
        out.append(QJsonObject{{"kind", kind}, {"at", where(item)}, {"text", item->property("text").toString().left(90)},
            {"id", item->objectName()}, {"x", int(spot.x())}, {"y", int(spot.y())}, {"w", int(spot.width())}, {"h", int(spot.height())}});
    for (auto *child : item->childItems()) look(child, up, ignored, out);
}

void report()
{
    QJsonArray out;
    for (auto *window : QGuiApplication::topLevelWindows())
        if (auto *quick = qobject_cast<QQuickWindow *>(window); quick && quick->isVisible())
            look(quick->contentItem(), {}, false, out);
    const QString path = qEnvironmentVariable("BROS_UNHEARD");
    QFile file(path + ".new");
    if (file.open(QFile::WriteOnly)) {
        file.write(QJsonDocument(out).toJson());
        file.close();
        std::rename(qPrintable(path + ".new"), qPrintable(path));
    }
}
}

QPlatformAccessibility *QPlatformIntegration::accessibility() const
{
    static auto *bridge = [] {
        if (qEnvironmentVariableIsSet("BROS_UNHEARD")) {
            auto *timer = new QTimer(qApp);
            QObject::connect(timer, &QTimer::timeout, timer, report);
            timer->start(700);
        }
        return new QSpiAccessibleBridge;
    }();
    return bridge;
}

// The page's own helpers start without it.
__attribute__((constructor)) static void once() { unsetenv("LD_PRELOAD"); }
