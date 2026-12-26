"""Entry point for every lingo move: `python3 -m lingo.main <move> [args]` (the bin/ wrappers call run())."""
import sys

LINGO_SUBS = {"check", "gen", "export", "complete", "values", "tip", "motd", "prompt", "help", "routes", "welcome"}
# lingo's own moves (run in-process when a sentence resolves to one of them)
MOVES = {"what", "why", "how", "where", "keys", "sup", "oops", "rig", "palette", "term", "lingo", "say", "battery",
         "heat", "load", "hogs", "changes", "kill", "undo", "set", "get", "list", "try", "reset"}
SENTENCE_FIRST = {"what", "why", "how", "where", "keys", "sup", "oops", "rig"}


def cli_lingo(argv) -> int:
    from . import catalog, term
    sub = argv[0] if argv else "check"
    rest = argv[1:]
    if sub in ("-h", "--help", "help"):
        from .what import _help
        cat = catalog.load()
        if sub != "help" or not rest:
            return _help(cat, "lingo", term.Paint())
        # `bro help MOVE [SUB…]` (the dispatcher asks here first): the card of the longest documented command path,
        # hidden component-name aliases resolved (`bro help drip set` = `bro help fx set`); 1 = not a documented move
        from .env import products
        words = products.pet_args([w for w in rest if not w.startswith("-")])
        if " ".join(words).casefold() in products.spellings(products.TUTORIAL_GUIDE):
            from .what import explain
            term.out(explain(cat, words, term.Paint())[0])
            return 0
        if words and words[0] in ("set", "get", "list", "try", "reset"):
            from .settings import help_lines
            term.out(help_lines(words))
            return 0
        if words:
            alias = {a: it["path"] for it in cat.of_kind("command") if " " not in it["path"] for a in it.get("aliases", [])}
            alias.update(catalog.DISPATCHER_ALIASES)
            if words[0] not in cat.commands and words[0] in alias and alias[words[0]] in cat.commands:
                words[0] = alias[words[0]]
            for n in range(len(words), 0, -1):
                if cat.command(" ".join(words[:n])):
                    return _help(cat, " ".join(words[:n]), term.Paint())
        return 1
    if sub == "check":
        from . import verify
        return verify.main(rest)
    if sub == "gen":
        from . import complete
        if not rest or rest[0] not in ("fish", "zsh", "bash", "routes", "zsh-hl"):
            print("usage: bro lingo gen fish|zsh|bash|routes|zsh-hl", file=sys.stderr)
            return 64
        sys.stdout.write(complete.generate(rest[0]))
        return 0
    if sub == "routes":
        from . import complete
        sys.stdout.write(complete.generate("routes"))
        return 0
    if sub == "export":
        import json
        cat = catalog.load()
        print(json.dumps({"items": cat.items, "tips": cat.tips, "files": cat.files}, indent=1, ensure_ascii=False))
        return 0
    if sub == "complete":
        from . import complete
        return complete.cli(rest)
    if sub == "values":
        from . import values
        for v, d in values.provide("@" + rest[0] if rest else None):
            print(f"{v}\t{d}" if d else v)
        return 0
    if sub == "tip":
        from . import what
        t = what.tip(catalog.load(), advance="--next" in rest)
        p = term.Paint()
        print(p.markup(t) if t else "")
        return 0
    if sub == "motd":
        from . import brot
        return brot.motd(rest)
    if sub == "prompt":
        from . import brot
        return brot.prompt(rest)
    if sub == "welcome":
        from . import welcome
        return welcome.cli(rest)
    cat = catalog.load()
    for size in range(len(argv), 0, -1):
        item = cat.builtin_paths.get(" ".join(["lingo", *argv[:size]]))
        if item:
            return run_builtin(item["handler"], argv[size:], cat)
    print(f"bro lingo: no such move {sub!r} (check | gen SHELL | export)", file=sys.stderr)
    return 64



def run_builtin(handler, argv, cat=None):
    from . import catalog
    cat = cat or catalog.load()
    item = cat.handlers.get(handler)
    if item is None:
        return 64
    if handler == "whats-new":
        from . import env
        sys.path.insert(0, str(env.ROOT / "core/lib"))
        from whats_new import installed
        return installed(argv, env.ROOT)
    if handler == "misses":
        from . import misses
        return misses.cli(argv, item, cat)
    return 64

def run(move: str, argv: list[str]) -> int:
    from . import env
    env.one_command = True
    try:
        if move in ("set", "get", "list", "try", "reset"):
            from .settings import cli
            return cli(move, argv)
        if move in SENTENCE_FIRST and argv:
            from .say import try_sentence
            rc = try_sentence(move, argv)
            if rc is not None:
                return rc
        if move == "say":
            from .say import cli_say as f
        elif move in ("battery", "heat", "load", "hogs", "changes"):
            from .stats import cli_report
            return cli_report(move, argv) or 0
        elif move == "kill":
            from .stats import cli_kill as f
        elif move == "undo":
            from .stats import cli_undo as f
        elif move == "what":
            from .what import cli_what as f
        elif move == "how":
            from .what import cli_how as f
        elif move == "where":
            from .what import cli_where as f
        elif move == "why":
            from .why import cli_why as f
        elif move == "sup":
            from .why import cli_sup as f
        elif move == "oops":
            from .why import cli_oops as f
        elif move == "rig":
            from .why import cli_rig as f
        elif move == "keys":
            from .keys import cli_keys as f
        elif move == "palette":
            from .palette import cli_palette as f
        elif move == "term":
            from .brot import cli_term as f
        elif move == "lingo":
            f = cli_lingo
        else:
            print(f"lingo: unknown move {move}", file=sys.stderr)
            return 64
        return f(argv) or 0
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(run(sys.argv[1], sys.argv[2:]))
