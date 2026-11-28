# BrOS / HyprBro

BrOS pairs CachyOS with HyprBro, a Hyprland desktop with coordinated themes, animated window effects and a configurable status bar. This is an early source release for the Arch Linux family. Start in a disposable CachyOS installation.

![Golden Era procedural wallpaper](longboard/decks/golden-era/wallpaper.jpg)

Run `bin/bro install --dry-run` to inspect the installation plan. Run `bin/bro install` to apply it. The installer can adopt an existing Hyprland configuration. After installation, run `bro doctor` for diagnostics.

Press **Super + Ctrl + Alt + B** to disable effects across logins. From a TTY, run `bro bail`. Use `bro unbail` to enable them again.

Updates come from a configured HTTPS Git source. The client checks release tags against the trusted SSH signing key. Run `bro update check` to check for a release. See [signed updates](docs/UPDATES.md).

Original code uses the [MIT license](LICENSE). Fonts, protocol definitions and artwork have [separate notices](THIRD-PARTY-NOTICES.md).
