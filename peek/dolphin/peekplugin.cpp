// Quick Peek in Dolphin: Space on a picked file shows it (hyprbro-peek), arrows move on. SPDX-License-Identifier: MIT
//
// Dolphin loads everything in kf6/overlayicon when it opens a folder. This plugin draws no overlay; it is the way in. It
// listens for Space inside Dolphin's file list, tells the peek which file and which come next, and moves Dolphin's own
// selection when the peek asks. The peek is a program of its own: if it stops, Dolphin doesn't notice.
//
// The classes below are Dolphin's (libdolphinprivate, 26.08): only the functions used here, none of them called through a
// vtable. Should a later Dolphin lack one, this plugin doesn't load, and Space is Dolphin's again.
#include <KFileItem>
#include <KOverlayIconPlugin>

#include <QAbstractScrollArea>
#include <QApplication>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusVirtualObject>
#include <QFileInfo>
#include <QKeyEvent>
#include <QPointer>
#include <QSocketNotifier>
#include <QStandardPaths>
#include <QTimer>

#include <cstring>
#include <fcntl.h>
#include <optional>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

class DolphinView : public QWidget
{
public:
    enum Mode { IconsView = 0, DetailsView, CompactView };
    Mode viewMode() const;
    KFileItemList items() const;
    KFileItemList selectedItems() const;
};
class KItemListSelectionManager : public QObject
{
public:
    int currentItem() const;
};
class KItemListView
{
public:
    QRectF itemContextRect(int index) const;
};
class KItemListController : public QObject
{
public:
    KItemListView *view() const;
    KItemListSelectionManager *selectionManager() const;
};
class KItemListContainer : public QAbstractScrollArea
{
public:
    KItemListController *controller() const;
};
class KItemListKeyboardSearchManager : public QObject
{
public:
    bool isSearchAsYouTypeActive() const;
};

namespace
{
bool isA(const QObject *o, const char *name)
{
    return o && o->inherits(name);
}
QByteArray pathOf(const KFileItem &i)
{
    return i.isNull() ? QByteArray() : QFile::encodeName(i.mostLocalUrl().toLocalFile());
}

class Peek : public QDBusVirtualObject
{
public:
    explicit Peek(QObject *parent)
        : QDBusVirtualObject(parent)
    {
        qApp->installEventFilter(this);
        // `bro peek at this file` knocks here
        QDBusConnection::sessionBus().registerVirtualObject(QStringLiteral("/hyprbro/peek"), this);
    }
    ~Peek() override
    {
        hangUp();
    }

    QString introspect(const QString &) const override
    {
        return QStringLiteral("<interface name=\"dev.hyprbro.Peek\"><method name=\"Peek\"><arg type=\"b\" direction=\"out\"/></method></interface>\n");
    }
    bool handleMessage(const QDBusMessage &m, const QDBusConnection &bus) override
    {
        if (m.member() != QLatin1String("Peek"))
            return false;
        KItemListContainer *best = nullptr;
        const auto all = QApplication::allWidgets();
        for (QWidget *w : all) {
            if (isA(w, "KItemListContainer") && w->isVisible() && viewOf(w) && (!best || w->hasFocus()))
                best = static_cast<KItemListContainer *>(w);
        }
        bus.send(m.createReply(best && open(best)));
        return true;
    }

    bool eventFilter(QObject *o, QEvent *e) override
    {
        if (e->type() != QEvent::ShortcutOverride && e->type() != QEvent::KeyPress)
            return false;
        auto *k = static_cast<QKeyEvent *>(e);
        if (k->key() != Qt::Key_Space || k->modifiers() != Qt::NoModifier || !isA(o, "KItemListContainer"))
            return false;
        auto *list = static_cast<KItemListContainer *>(o);
        DolphinView *view = viewOf(list);
        if (!view || (m_line < 0 && !wanted()))
            return false;
        // a name being typed keeps its spaces
        const auto kids = list->controller()->findChildren<QObject *>();
        for (QObject *c : kids) {
            if (isA(c, "KItemListKeyboardSearchManager") && static_cast<KItemListKeyboardSearchManager *>(c)->isSearchAsYouTypeActive())
                return false;
        }
        if (m_line < 0 && !canPeek(view))
            return false;
        if (e->type() == QEvent::ShortcutOverride) {
            // Space is also the key of Dolphin's selection mode: this one is ours
            e->accept();
            return true;
        }
        if (k->isAutoRepeat())
            return true;
        if (m_line >= 0)
            say({"close"});
        else
            open(list);
        return true;
    }

private:
    QPointer<KItemListContainer> m_list;
    KFileItemList m_picked;   // several picked: the arrows stay among them
    int m_at = 0;
    int m_line = -1;
    QSocketNotifier *m_ear = nullptr;
    QByteArray m_heard;

    static DolphinView *viewOf(QWidget *w)
    {
        for (; w; w = w->parentWidget())
            if (isA(w, "DolphinView"))
                return static_cast<DolphinView *>(w);
        return nullptr;
    }
    // the Toggle "Space peeks at files" (peek/bin/bro-peek writes it)
    static bool wanted()
    {
        const QString home = QStandardPaths::writableLocation(QStandardPaths::HomeLocation);
        QFile f(qEnvironmentVariable("HYPRBRO_CONFIG", qEnvironmentVariable("XDG_CONFIG_HOME", home + QStringLiteral("/.config")) + QStringLiteral("/hyprbro")) + QStringLiteral("/peek.json"));
        return !f.open(QIODevice::ReadOnly) || !f.read(200).contains("false");
    }
    static bool canPeek(DolphinView *view)
    {
        const KFileItemList picked = view->selectedItems();
        for (const KFileItem &i : picked)
            if (!pathOf(i).isEmpty())
                return true;
        return false;
    }

    bool open(KItemListContainer *list)
    {
        DolphinView *view = viewOf(list);
        if (m_line >= 0 || !view || !canPeek(view))
            return false;
        m_list = list;
        m_picked = view->selectedItems();
        m_at = 0;
        if (m_picked.count() < 2) {
            m_picked.clear();
        } else {
            // in the order they lie, starting with the one the keyboard is on
            KFileItemList sorted;
            const KFileItemList all = view->items();
            for (const KFileItem &i : all)
                if (m_picked.contains(i) && !pathOf(i).isEmpty())
                    sorted.append(i);
            m_picked = sorted;
            const int cur = list->controller()->selectionManager()->currentItem();
            if (cur >= 0 && cur < all.count())
                m_at = qMax(0, int(m_picked.indexOf(all.at(cur))));
        }
        const QByteArray dir = QFile::encodeName(qEnvironmentVariable("HYPRBRO_LIB", QStandardPaths::writableLocation(QStandardPaths::HomeLocation) + QStringLiteral("/.local/lib/hyprbro")));
        const QByteArray program = dir + "/peek/hyprbro-peek", pid = QByteArray::number(getpid());
        int s[2];
        if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, s) < 0)
            return false;
        posix_spawn_file_actions_t fa;
        posix_spawn_file_actions_init(&fa);
        posix_spawn_file_actions_adddup2(&fa, s[1], STDIN_FILENO);
        posix_spawnattr_t at;
        posix_spawnattr_init(&at);
        posix_spawnattr_setflags(&at, POSIX_SPAWN_SETSID);
        char *argv[] = {const_cast<char *>(program.constData()), const_cast<char *>("--files"), const_cast<char *>(pid.constData()), nullptr};
        pid_t child = 0;
        const int bad = posix_spawn(&child, program.constData(), &fa, &at, argv, environ);
        posix_spawn_file_actions_destroy(&fa);
        posix_spawnattr_destroy(&at);
        close(s[1]);
        if (bad) {
            close(s[0]);
            return false;
        }
        m_line = s[0];
        m_child = child;
        fcntl(m_line, F_SETFL, O_NONBLOCK);
        m_heard.clear();
        m_ear = new QSocketNotifier(m_line, QSocketNotifier::Read, this);
        connect(m_ear, &QSocketNotifier::activated, this, [this] { hear(); });
        show();
        return true;
    }
    pid_t m_child = 0;

    void hangUp()
    {
        if (m_line < 0)
            return;
        delete m_ear;
        m_ear = nullptr;
        close(m_line);
        m_line = -1;
        const pid_t child = m_child;
        // it ends with the line; this only clears its name off Dolphin's list
        if (qApp && waitpid(child, nullptr, WNOHANG) == 0)
            QTimer::singleShot(1500, qApp, [child] { waitpid(child, nullptr, WNOHANG); });
    }
    void say(const QList<QByteArray> &words)
    {
        QByteArray m;
        for (const QByteArray &w : words)
            m += (w.isEmpty() ? QByteArray("-") : w) + '\0';
        m += '\0';
        if (m_line >= 0 && send(m_line, m.constData(), size_t(m.size()), MSG_NOSIGNAL) != m.size())
            hangUp();
    }

    // Which file, how far along, where its icon is, and who its neighbors are.
    void show()
    {
        DolphinView *view = m_list ? viewOf(m_list) : nullptr;
        if (!view)
            return hangUp();
        const KFileItemList all = view->items();
        KItemListController *c = m_list->controller();
        KFileItem item;
        int index = -1, count = 0;
        const KFileItemList &row = m_picked.isEmpty() ? all : m_picked;
        if (m_picked.isEmpty()) {
            index = c->selectionManager()->currentItem();
            const KFileItemList picked = view->selectedItems();
            if (index < 0 || index >= all.count() || (!picked.isEmpty() && !picked.contains(all.at(index))))
                index = picked.isEmpty() ? -1 : int(all.indexOf(picked.first()));
        } else {
            index = m_at;
        }
        count = int(row.count());
        if (index < 0 || index >= count)
            return;
        item = row.at(index);
        const int place = m_picked.isEmpty() ? index : int(all.indexOf(item));
        QByteArray rect;
        if (place >= 0) {
            const QRectF r = c->view()->itemContextRect(place);
            const QPoint o = m_list->viewport()->mapTo(m_list->window(), QPoint(0, 0));
            const QRectF seen = QRectF(r.translated(o)).intersected(QRectF(QRect(o, m_list->viewport()->size())));
            if (seen.width() > 8 && seen.height() > 8)
                rect = QByteArray::number(seen.x()) + ',' + QByteArray::number(seen.y()) + ',' + QByteArray::number(seen.width()) + ',' + QByteArray::number(seen.height());
        }
        QByteArray path = pathOf(item);
        if (path.isEmpty())
            path = QByteArray("/") + QFile::encodeName(item.name());   // not on this computer: the card says so
        say({"show", QByteArray::number(index), QByteArray::number(count), rect, path, index + 1 < count ? pathOf(row.at(index + 1)) : QByteArray(),
             index > 0 ? pathOf(row.at(index - 1)) : QByteArray()});
    }

    void press(int key)
    {
        QKeyEvent down(QEvent::KeyPress, key, Qt::NoModifier), up(QEvent::KeyRelease, key, Qt::NoModifier);
        QCoreApplication::sendEvent(m_list, &down);
        if (m_list)
            QCoreApplication::sendEvent(m_list, &up);
    }
    void hear()
    {
        char b[512];
        const ssize_t n = recv(m_line, b, sizeof b, 0);
        if (n <= 0 && !(n < 0 && (errno == EAGAIN || errno == EINTR)))
            return hangUp();
        if (n > 0)
            m_heard.append(b, n);
        for (qsizetype i; m_line >= 0 && (i = m_heard.indexOf('\n')) >= 0;) {
            const QByteArray w = m_heard.left(i);
            m_heard.remove(0, i + 1);
            if (!m_list)
                return hangUp();
            if (w == "open") {
                press(Qt::Key_Return);
            } else if (w.startsWith("key ")) {
                move(w.mid(4));
                show();
            }
        }
    }
    void move(const QByteArray &w)
    {
        if (!m_picked.isEmpty()) {
            const int last = int(m_picked.count()) - 1;
            m_at = w == "home" ? 0 : w == "end" ? last : qBound(0, m_at + (w == "left" || w == "up" ? -1 : 1), last);
            return;
        }
        // In a list, left and right mean the file above and below; folders stay folded.
        const DolphinView *view = viewOf(m_list);
        const bool list = view && view->viewMode() == DolphinView::DetailsView;
        press(w == "home" ? Qt::Key_Home : w == "end" ? Qt::Key_End : w == "up" || (list && w == "left") ? Qt::Key_Up
              : w == "down" || (list && w == "right") ? Qt::Key_Down : w == "left" ? Qt::Key_Left : Qt::Key_Right);
    }
};
}

class HyprbroPeekPlugin : public KOverlayIconPlugin
{
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "dev.hyprbro.peek" FILE "peekplugin.json")
public:
    explicit HyprbroPeekPlugin(QObject *parent = nullptr)
        : KOverlayIconPlugin(parent)
    {
        // Every view makes its own plugin objects from the one library; one ear is enough. The widgets make this Dolphin.
        static QPointer<Peek> one;
        if (!one && qobject_cast<QApplication *>(QCoreApplication::instance()))
            one = new Peek(qApp);
    }
    QStringList getOverlays(const QUrl &) override
    {
        return {};
    }
};

#include "peekplugin.moc"
