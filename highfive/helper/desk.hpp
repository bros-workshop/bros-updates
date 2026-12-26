// The desktop around the helper: may a camera be on right now, and does the person see that it is?
#pragma once

#include <map>
#include <string>
#include <variant>
#include <vector>

struct sd_bus;

namespace highfive {

    // Just enough JSON to read what the desktop answers.
    struct Json {
        std::variant<std::monostate, bool, double, std::string, std::vector<Json>, std::map<std::string, Json>> is;
        // Reads one value from the front of `text` and moves past it. Anything malformed reads as nothing.
        static Json read(std::string_view& text);
        const Json& operator[](const std::string& key) const;
        const Json& operator[](size_t i) const;
        size_t      size() const;
        bool        yes() const { return std::holds_alternative<bool>(is) && std::get<bool>(is); }
        bool        no() const { return std::holds_alternative<bool>(is) && !std::get<bool>(is); }
        double      number() const { return std::holds_alternative<double>(is) ? std::get<double>(is) : 0; }
        std::string words() const { return std::holds_alternative<std::string>(is) ? std::get<std::string>(is) : std::string{}; }
    };

    class Desk {
      public:
        Desk(); // reads where everything is from the environment
        ~Desk();
        Desk(const Desk&) = delete;

        std::string runtime; // XDG_RUNTIME_DIR
        std::string state;   // BrOS's own state folder

        // Empty while a camera may be on. Otherwise why it may not: locked, asleep, Bail, a game, somebody else's session.
        std::string refusal();
        // Reads the login service's news. Refusal() knows about it afterwards.
        int         busFd() const;
        void        busNews();

        std::string compositor(const std::string& request, size_t limit = 262144) const;
        std::string shell(const std::string& request, size_t limit = 8192) const;
        // The bar with the sign is on this display, awake, in front, and nothing covers it.
        bool        barVisible(const std::string& output) const;

      private:
        void session();
        std::string m_compositor, m_shell, m_session;
        int         m_owner  = 0;
        sd_bus*     m_bus    = nullptr;
        bool        m_locked = true, m_away = true, m_asleep = true;
        friend struct Mail;
    };

    // The sign on Top Shelf. The camera may be on only while this is known to be drawn: the helper asks with a word nobody
    // can know beforehand, and the shell writes it back once the screen has shown it.
    class Sign {
      public:
        Sign(Desk& desk, const char* what); // what the camera is for: "stop" or "turn"
        ~Sign();
        // Call several times a second. True while the sign is on screen.
        bool        shown();
        std::string request() const { return m_desk.runtime + "/bro-hands-request"; }

      private:
        std::string frame() const { return m_desk.runtime + "/bro-hands-frame"; }
        void        notify() const;
        Desk&       m_desk;
        std::string m_word, m_what, m_output;
        double      m_asked = 0, m_nudged = 0;
        long long   m_stamp = 0;
    };

    std::string readFile(const std::string& path, size_t limit = 65536);
}
