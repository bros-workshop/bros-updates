"""Completion engine + shell script generators. One engine for fish, zsh, bash and the palette, so they can
never disagree. `bro <TAB>` itself is static in the generated scripts (instant, no python); everything after
the first word asks the engine (`bro lingo complete --shell S -- WORDS… -- CUR`)."""
import os
import re
import shlex
import sys

from . import catalog, grammar, values

FILES = "__files__"


def _canon(cat, words: list[str]) -> list[str]:
    """Map an alias first word (longboard -> deck)."""
    if words:
        for it in cat.top_commands(include_hidden=True):
            if words[0] in it.get("aliases", []):
                return [it["path"]] + words[1:]
    return words


def _flag(node: dict, name: str):
    for f in node.get("flags", []):
        if f["name"] == name:
            return f
    return None


def builtin_candidates(cat, words, cur):
    """Complete each word in compound commands without suggesting a partial invocation as a command."""
    result = []
    for item in cat.handlers.values():
        for spelling in (item["path"], *item.get("aliases", [])):
            if spelling != item["path"] and not cur and not words:
                continue
            parts = spelling.split()
            if len(parts) > len(words) and parts[:len(words)] == words:
                token = parts[len(words)]
                if token.startswith(cur):
                    result.append((token, item["summary"], "move"))
    return list(dict.fromkeys(result))


def candidates(cat, words: list[str], cur: str) -> list[tuple[str, str, str]]:
    """[(value, description, kind)] for the word being typed (cur) after `bro words…`.
    kind: move | flag | value | files."""
    words = _canon(cat, [w for w in words if w != ""])
    builtins = builtin_candidates(cat, words, cur)
    if builtins and words:
        return builtins
    if " ".join(words) in cat.builtin_paths:
        return _filter([("-h", "show help for the report", "flag"), ("--help", "show help for the report", "flag")], cur) if cur.startswith("-") else []
    if words and words[0] in ("set", "get", "list", "try", "reset"):
        from .settings import completions
        return completions(words, cur)
    # walk the command tree
    path, i = "", 0
    while i < len(words):
        nxt = (path + " " + words[i]).strip()
        if cat.command(nxt) and not (cat.command(nxt).get("planned") and not catalog.command_exists(nxt.split()[0])):
            path = nxt
            i += 1
        else:
            break
    node = cat.command(path) if path else None
    rest = words[i:]
    out = []
    if node is None and not path:
        if cur.startswith("-"):
            return [("--help", "every move", "flag"), ("--version", "which HyprBro", "flag")]
        if words:  # a sentence: ride the …, make it …, turn off …
            return [(w, d, "word") for w, d in grammar.next_words(words, cur, cat)]
        for it in cat.top_commands():
            out.append((it["path"], it.get("summary", ""), "move"))
            # component names (pacer, fluid, …) stay reachable but are only offered once typed
            for a in it.get("aliases", []):
                if cur and a.startswith(cur) and not it["path"].startswith(cur):
                    out.append((a, it.get("summary", "") + f" (= bro {it['path']})", "move"))
        out = _filter(out, cur) + builtins
        if cur:  # sentence starters too, once something is typed (bro ri<TAB> -> rig, ride)
            have = {o[0] for o in out}
            out += [(w, "a sentence: " + d, "word") for w, d in grammar.next_words([], cur, cat) if w not in have]
        return out
    # value of a flag?
    if rest and rest[-1].startswith("-"):
        f = _flag(node, rest[-1])
        if f and f.get("arg"):
            vs = values.provide(f.get("values"))
            return _filter([(v, d, "value") for v, d in vs], cur) if vs else [(FILES, "", "files")]
    if cur.startswith("-"):
        flags = [(f["name"], f.get("summary", ""), "flag") for f in node.get("flags", []) if not f.get("hidden")]
        return _filter(flags, cur)
    # positionals consumed so far (skip flags and their values)
    pos, j = 0, 0
    while j < len(rest):
        w = rest[j]
        if w.startswith("-"):
            f = _flag(node, w.split("=", 1)[0])
            if f and f.get("arg") and "=" not in w:
                j += 1
        else:
            pos += 1
        j += 1
    kids = cat.children(path)
    sent = []
    if len(path.split()) == 1:  # `bro why is …`, `bro lock the …`: sentences that start with a move's own name
        own = {k["path"].split()[-1] for k in kids}
        sent = [(w, d, "word") for w, d in grammar.next_words(words, cur, cat) if w not in own and not w.startswith("<")]
    if kids and pos == 0:
        out = [(k["path"].split()[-1], k.get("summary", ""), "move") for k in kids]
        return _filter(out, cur) + sent
    args = node.get("args", [])
    if not args:
        return sent
    a = args[min(pos, len(args) - 1)] if (pos < len(args) or args[-1].get("repeat")) else None
    if a is None:
        return []
    vs = values.provide(a.get("values"))
    if not vs:
        name = a.get("name", "")
        if name in ("FILE", "DIR", "PATH") or "FILE" in name:
            return [(FILES, "", "files")]
        if pos and words[1:2] == ["set"]:
            from .rescue import candidate_rows
            following = {}
            for argv, desc in candidate_rows(words):
                if argv[:len(words)] == words and len(argv) == len(words) + 1 and "<" not in argv[-1]:
                    following.setdefault(argv[-1], desc)
            return _filter([(v, d, "value") for v, d in following.items()], cur)
        return []
    if "," in cur and a.get("name") == "ACTS":  # comma lists: complete the last item
        head = cur.rsplit(",", 1)[0] + ","
        return [(head + v, d, "value") for v, d in vs if (head + v).startswith(cur)]
    return _filter([(v, d, "value") for v, d in vs], cur) + (sent if pos == 0 else [])


def _filter(items, cur):
    if not cur:
        return items
    pre = [x for x in items if x[0].startswith(cur)]
    if pre:
        return pre
    lc = cur.lower()
    return [x for x in items if lc in x[0].lower()]


# ------------------------------------------------------------------------------------------- CLI
def cli(argv) -> int:
    """bro lingo complete --shell fish|zsh|bash|plain -- WORD… -- CUR"""
    shell = "plain"
    if argv[:1] == ["--shell"] and len(argv) > 1:
        shell = argv[1]
        argv = argv[2:]
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if "--" in argv:
        k = len(argv) - 1 - argv[::-1].index("--")
        words, cur = argv[:k], (argv[k + 1] if k + 1 < len(argv) else "")
    else:
        words, cur = argv[:-1], (argv[-1] if argv else "")
    cat = catalog.load()
    res = candidates(cat, words, cur)
    w = sys.stdout.write
    for v, d, kind in res:
        d = " ".join(d.replace("`", "").replace("**", "").split())
        if len(d) > 70:
            d = d[:69] + "…"
        if shell == "fish":
            w(f"{v}\t{d}\n" if d else f"{v}\n")
        elif shell == "zsh":
            w(v.replace(":", "\\:") + (f":{d}" if d else "") + "\n")
        else:
            w(v + "\n")
    return 0


# ------------------------------------------------------------------------------------------- generators
HEADER = "# bro completions for {shell} — generated by `bro lingo gen {shell}` from lingo's catalog. Don't edit;\n" \
         "# lingo/hooks/install writes this file and removes it on uninstall.\n"


def _tops(cat):
    return ([(it["path"], it.get("summary", "")) for it in cat.top_commands() if not it.get("handler")]
            + [(word, desc) for word, desc, _ in builtin_candidates(cat, [], "")])


def _q(s: str, quote="'") -> str:
    s = " ".join(s.replace("`", "").replace("**", "").split())
    return s.replace("\\", "\\\\").replace(quote, "\\" + quote) if quote == '"' else s.replace("'", "'\\''")


def generate(shell: str) -> str:
    cat = catalog.load()
    tops = _tops(cat)
    py = "python3 -I -S -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from lingo.complete import cli; sys.exit(cli(sys.argv[1:]))'"
    if shell == "fish":
        lines = [HEADER.format(shell=shell).rstrip("\n"), "",
                 "function __bro_root --description 'where HyprBro lives'",
                 "    if set -q HYPRBRO_ROOT; and test -d \"$HYPRBRO_ROOT/lingo\"",
                 "        echo $HYPRBRO_ROOT; return",
                 "    end",
                 "    if set -q __bro_root_cache; echo $__bro_root_cache; return; end",
                 "    set -l b (command -s bro)",
                 "    if test -n \"$b\"",
                 "        set -g __bro_root_cache (path dirname (path dirname (realpath $b)))",
                 "        echo $__bro_root_cache",
                 "    end",
                 "end", "",
                 "function __bro_complete --description 'ask lingo what fits here'",
                 "    set -l root (__bro_root); or return",
                 "    set -l words (commandline -opc)",
                 "    set -e words[1]",
                 "    set -l cur (commandline -ct)",
                 f"    set -l out ({py} $root/lingo/lib --shell fish -- $words -- \"$cur\" 2>/dev/null)",
                 "    for l in $out",
                 "        if test \"$l\" = __files__",
                 "            __fish_complete_path \"$cur\"",
                 "        else",
                 "            echo $l",
                 "        end",
                 "    end",
                 "end", "",
                 "complete -c bro -f",
                 "complete -c bro -n __fish_use_subcommand -s h -l help -d 'every move'",
                 "complete -c bro -n __fish_use_subcommand -l version -d 'which HyprBro'"]
        for v, d in tops:
            lines.append(f"complete -c bro -n __fish_use_subcommand -a '{_q(v)}' -d '{_q(d)}'")
        lines.append("complete -c bro -n 'not __fish_use_subcommand' -a '(__bro_complete)'")
        lines.append("# sentence starters (ride, make, turn…) once a first letter is typed")
        lines.append("complete -c bro -n '__fish_use_subcommand; and test -n (commandline -ct)' -a '(__bro_complete)'")
        return "\n".join(lines) + "\n"
    if shell == "zsh":
        lines = ["#compdef bro", HEADER.format(shell=shell).rstrip("\n"), "",
                 "_bro_root() {",
                 "  if [[ -n $HYPRBRO_ROOT && -d $HYPRBRO_ROOT/lingo ]]; then print -r -- $HYPRBRO_ROOT; return; fi",
                 "  local b=${commands[bro]}",
                 "  [[ -n $b ]] && print -r -- ${b:A:h:h}",
                 "}", "",
                 "_bro() {",
                 "  local -a moves vals",
                 "  moves=("]
        for v, d in tops:
            lines.append(f"    '{_q(v).replace(':', chr(92) + ':')}:{_q(d)}'")
        lines += ["  )",
                  "  if (( CURRENT == 2 )) && [[ -z ${words[CURRENT]} ]]; then",
                  "    _describe -t moves 'bro move' moves",
                  "    return",
                  "  fi",
                  "  local root; root=$(_bro_root) || return 1",
                  f"  vals=(\"${{(@f)$({py} $root/lingo/lib --shell zsh -- \"${{(@)words[2,CURRENT-1]}}\" -- \"${{words[CURRENT]}}\" 2>/dev/null)}}\")",
                  "  if [[ ${vals[1]} == __files__ ]]; then _files; return; fi",
                  "  (( ${#vals} )) && [[ -n ${vals[1]} ]] && _describe -t values 'bro' vals",
                  "}", "",
                  "if [[ $zsh_eval_context[-1] == loadautofunc ]]; then _bro \"$@\"; else compdef _bro bro; fi"]
        return "\n".join(lines) + "\n"
    if shell == "bash":
        mv = " ".join(v for v, _ in tops)
        lines = [HEADER.format(shell=shell).rstrip("\n"), "",
                 "_bro_root() {",
                 "  if [[ -n ${HYPRBRO_ROOT:-} && -d $HYPRBRO_ROOT/lingo ]]; then printf '%s\\n' \"$HYPRBRO_ROOT\"; return; fi",
                 "  local b; b=$(type -P bro) || return 1",
                 "  b=$(readlink -f \"$b\") && printf '%s\\n' \"${b%/bin/bro}\"",
                 "}", "",
                 "_bro() {",
                 "  local cur=${COMP_WORDS[COMP_CWORD]}",
                 "  if (( COMP_CWORD == 1 )) && [[ -z $cur ]]; then",
                 f"    COMPREPLY=($(compgen -W '{mv} --help --version' -- \"$cur\"))",
                 "    return",
                 "  fi",
                 "  local root; root=$(_bro_root) || return",
                 "  local IFS=$'\\n'",
                 f"  local out=($({py} \"$root/lingo/lib\" --shell bash -- \"${{COMP_WORDS[@]:1:COMP_CWORD-1}}\" -- \"$cur\" 2>/dev/null))",
                 "  if [[ ${out[0]:-} == __files__ ]]; then COMPREPLY=($(compgen -f -- \"$cur\")); compopt -o filenames 2>/dev/null; return; fi",
                 "  COMPREPLY=(\"${out[@]}\")",
                 "}",
                 "complete -F _bro bro"]
        return "\n".join(lines) + "\n"
    if shell == "routes":
        return routes(cat)
    if shell == "zsh-hl":
        return zsh_highlight(cat)
    raise ValueError(shell)


def _glob_token(kind, val, names) -> str | None:
    """zsh extendedglob for one pattern token on a filler-free, single-spaced line (None = token vanishes)."""
    if kind == "lit":
        alts = [" ".join(w for w in a.split() if w not in grammar.FILLER) for a in val]
        alts = sorted({a for a in alts}, key=len, reverse=True)
        if alts == [""]:
            return None
        body = "|".join(_gq(a) for a in alts if a)
        return f"({body})" + ("" if all(alts) else "#")  # an alternative made only of filler: may be empty
    if val in names:
        return "(" + "|".join(_gq(n) for n in names[val]) + ")"
    if val in ("rest", "thing", "task", "text", "number", "color"):
        return "?##"
    if val in ("key", "duration", "seconds"):
        return "[^ ]##( [^ ]##)#"
    return "[^ ]##"


def _gq(s: str) -> str:
    return "".join("\\" + c if c in "()[]|#*?~^<>" else c for c in s)


def zsh_highlight(cat) -> str:
    """zsh data for the live rainbow (lingo/shell/zsh/bro.zsh): the moves, and per first word the sentences that
    start with it as extendedglob patterns over a filler-free line (the shell strips the same filler words)."""
    nf = lambda n: " ".join(w for w in n.split() if w not in grammar.FILLER)  # noqa: E731
    names = {"deck": [v for v, _d in values.decks()] + [nf(d.split(" — ")[0].lower()) for _v, d in values.decks()],
             "level": [v for v, _d in values.send_levels()] + ["auto"] + list(grammar.LEVEL_SYN),
             "fire": [v for v, _d in values.drip_fire()] + list(grammar.FIRE_SYN),
             "open": [v for v, _d in values.drip_open()], "close": [v for v, _d in values.drip_close()],
             "saver": ["starfield", "plasma", "burnout", "glitch"], "profile": ["cockpit", "hud", "island"]}
    by = {}
    for ph in grammar.phrases(cat):
        for pat in ph.patterns:
            if not pat.toks or pat.toks[0][0] == "slot":
                continue
            g, ok = "", True
            for kind, val, opt in pat.toks:
                piece = _glob_token(kind, val, names)
                if piece is None:
                    continue
                g += f"( {piece}|)" if opt else f" {piece}"
            g = g[1:] if g.startswith(" ") else g.replace("( ", "(", 1) if g.startswith("( ") else g
            fws = {a.split()[0] for a in pat.toks[0][1] if a.split() and a.split()[0] not in grammar.FILLER} \
                if pat.toks[0][0] == "lit" else set()
            for fw in fws:
                by.setdefault(fw, set()).add(g)
    from .highlight import closed_settings, command_patterns
    from .highlight_settings import zsh_rules
    out = ["# generated by `bro lingo gen zsh-hl` from the catalog. Don't edit.",
           "typeset -gA __bro_hl_pat __bro_hl_command __bro_hl_domain", "typeset -ga __bro_hl_filler",
           "__bro_hl_filler=(" + " ".join(sorted(grammar.FILLER)) + ")"]
    for move, pattern in sorted(command_patterns(cat).items()):
        out.append(f"__bro_hl_command[{move}]=" + shlex.quote(pattern))
    out.append("__bro_hl_domain=(")
    for key, pattern in sorted(closed_settings(cat).items()):
        out.append(f"  {shlex.quote(key)} {shlex.quote(pattern)}")
    out.append(")")
    out.extend(zsh_rules())
    for fw in sorted(by):
        key = re.sub(r"([^\w-])", r"\\\1", fw)  # `noctalia's` as a key
        out.append(f"__bro_hl_pat[{key}]=" + shlex.quote("(" + "|".join(sorted(by[fw])) + ")"))
    return "\n".join(out) + "\n"


def builtin_dispatch(cat):
    route_lines = []
    for path, item in sorted(cat.builtin_paths.items(), key=lambda pair: -len(pair[0].split())):
        words = path.split()
        if path in cat.commands and cat.commands[path] is not item:
            raise catalog.CatalogError(f"catalog builtin route would replace command {path!r}")
        if not all(re.fullmatch(r"[a-z][a-z0-9-]*", word) for word in (*words, item["handler"])):
            raise catalog.CatalogError(f"invalid catalog builtin route {path!r}")
        condition = " && ".join(f'"${{{index}-}}" == {word}' for index, word in enumerate(words, 1))
        route_lines.append(f"    if [[ {condition} ]]; then")
        route_lines.append(f"        bro_catalog_handler={item['handler']} bro_catalog_words={len(words)}")
        route_lines.append("        return 0")
        route_lines.append("    fi")
    lines = ["# Generated from Lingo catalog handlers.", "bro_catalog_builtin() {"]
    lines.extend(route_lines)
    lines += ["    return 1", "}", "", "bro_catalog_menu() {"]
    for item in cat.handlers.values():
        entry = f"  {item['path']:<11} {item['summary']}"
        lines.append(f"    printf '%s\n' {shlex.quote(entry)}")
    lines += ["    :", "}", ""]
    return "\n".join(lines)


def routes(cat) -> str:
    """The dispatcher's table (lingo/catalog/routes): `pair MOVE WORD` for sentences that start with the name of a
    move that isn't lingo's own (lock it, send it, spot me, peace out, zone out…). `bro MOVE WORD …` goes to
    bro-say instead of the move. Unknown first words always go to bro-say (no table needed). Never shadows a
    real subcommand of that move."""
    from . import main
    exes = catalog.executables()
    tops = {it["path"]: it for it in cat.top_commands(include_hidden=True)}
    movename = set(exes) | set(tops) | set(catalog.DISPATCHER_ALIASES)
    pairs = set()
    for ph in grammar.phrases(cat):
        for pat in ph.patterns:
            firsts = pat.first_words()
            for f in firsts:
                if f not in movename or f in main.MOVES:
                    continue
                for w, kind in grammar._prefix_next(pat, [f]):
                    if kind == "slot":
                        continue
                    node = tops.get(f) or next((t for t in tops.values() if f in t.get("aliases", [])), None)
                    subs = {k["path"].split()[-1] for k in cat.children(node["path"], include_hidden=True)} if node else set()
                    if w in subs or w.startswith("-"):
                        continue
                    pairs.add((f, w))
    lines = ["# generated by `bro lingo gen routes` from the catalog's [[phrase]] entries — don't edit.",
             "# pair MOVE WORD: `bro MOVE WORD …` is a sentence (bro-say), not the move. Read by bin/bro (core)."]
    lines += [f"pair {a} {b}" for a, b in sorted(pairs)]
    return "\n".join(lines) + "\n"
