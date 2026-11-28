# lingo — licenses

All of lingo (catalog text, python, shell snippets, Lua fragment, tests, tools) is HyprBro's own code: **MIT**.
No third-party code or assets are copied into this directory.

Used at runtime, not shipped (system packages, called as programs or read as system fonts):
| what | license | how |
|---|---|---|
| kitty | GPL-3.0 | the HyprBro terminal is kitty started with a generated config (separate program) |
| JetBrains Mono, Inter | OFL-1.1 | fonts named in the generated kitty config (installed by fit / the distro) |
| fish, zsh, bash, bash-completion | GPL-2.0 / MIT-like / GPL-3.0 | completion scripts are loaded by these shells |
| fzf (optional, `bro palette --ui fzf`) | MIT | called as a program |
| python-pillow (dev tool `tools/ansi2png.py` and the nested test's shot conversion only) | MIT-CMU (HPND) | imported by dev/test tools, never at runtime |
