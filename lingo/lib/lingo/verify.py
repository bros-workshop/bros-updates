"""Catalog <-> CLI consistency (`bro lingo check`, lingo/test/run.sh).

Fails when: an executable bro-<sub> has no [[command]]; a documented command/subcommand/flag does not exist
in the CLI; the CLI has a subcommand or long flag the catalog doesn't mention (unless `ignore`d); a planned
command's executable appeared; a `see` reference or a `values` provider doesn't resolve; required fields
are missing. Read-only: argparse CLIs are imported (build_parser only), everything else is read as text.
"""
import argparse
import ast
import glob
import importlib
import json
import os
import re
import sys
from pathlib import Path

from . import catalog, env, values

IMPLICIT = {"-h", "--help"}
ARM = re.compile(r"^\s*([A-Za-z0-9_\-\" |.*]+?)\)\s*(.*)$")


class Problems(list):
    def add(self, where: str, msg: str):
        self.append(f"{where}: {msg}")


def _files(spec_files, exe: Path | None) -> list[Path]:
    out = []
    for g in spec_files or []:
        hits = sorted(glob.glob(str(env.ROOT / g)))
        out += [Path(h) for h in hits]
    if not spec_files and exe is not None:
        out.append(exe)
    return [p for p in out if p.is_file()]


def case_arms(text: str) -> list[str]:
    """Arms of the first column-0 `case "$1"/"${1:-x}"/"$cmd"/"$sub" in` (multi-line) of a shell script."""
    lines = text.split("\n")
    start = None
    for i, l in enumerate(lines):
        if re.match(r'^case\s+"\$\{?(1|cmd|sub)\b[^"]*"\s+in\s*$', l):
            start = i
            break
    if start is None:
        return []
    arms, depth = [], 1
    heredoc = None
    for l in lines[start + 1:]:
        if heredoc is not None:  # help text inside an arm is not code
            if l.strip() == heredoc:
                heredoc = None
            continue
        hd = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", l)
        if hd:
            heredoc = hd.group(1)
        code = l.split("#", 1)[0] if not l.lstrip().startswith("#") else ""
        if not code.strip():
            continue
        if re.search(r"\besac\b", code) and not re.search(r"\bcase\b", code):
            depth -= 1
            if depth == 0:
                break
            continue
        if re.search(r"\bcase\b.*\bin\b", code) and not re.search(r"\besac\b", code):
            depth += 1
            continue
        if depth == 1:
            m = ARM.match(code)
            if m and not m.group(1).strip().startswith(("[", "$")):
                for a in m.group(1).split("|"):
                    a = a.strip().strip('"')
                    if a and a != "*":
                        arms.append(a)
    return arms


def all_case_arms(text: str) -> list[str]:
    """Arms of EVERY column-0 `case "$1" in` (wrappers that handle flags in one case and subcommands in the next)."""
    lines = text.split("\n")
    out = []
    for i, l in enumerate(lines):
        if re.match(r'^case\s+"\$\{?(1|cmd|sub)\b[^"]*"\s+in\s*$', l):
            out += case_arms("\n".join(lines[i:]))
    return out


def py_literal(text: str, name: str):
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def _flags_of(it: dict) -> set[str]:
    return {f["name"] for f in it.get("flags", [])}


def _argparse_tree(spec: dict, where: str, probs: Problems):
    lib = env.ROOT / spec.get("lib", "")
    sys.path.insert(0, str(lib))
    try:
        mod = importlib.import_module(spec["module"])
        parser = getattr(mod, spec.get("parser", "build_parser"))()
    except Exception as e:  # noqa: BLE001
        probs.add(where, f"cannot build the argparse parser ({spec.get('module')}): {e}")
        return None
    finally:
        try:
            sys.path.remove(str(lib))
        except ValueError:
            pass

    def walk(p: argparse.ArgumentParser):
        node = {"options": set(), "positionals": [], "subs": {}, "hidden": set()}
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                shown = {ca.dest for ca in a._choices_actions}
                for name, sp in a.choices.items():
                    node["subs"][name] = walk(sp)
                    if name not in shown:
                        node["hidden"].add(name)
            elif a.option_strings:
                node["options"].update(a.option_strings)
            else:
                node["positionals"].append(a.dest)
        return node
    return walk(parser)


def _check_one_home(probs):
    """A component's cards live in one place: `<comp>/lingo.toml` once it exists. A second copy in
    lingo/catalog/<comp>.toml is never read (the loader prefers the component's file) and only rots."""
    cat = Path(os.environ["LINGO_CATALOG"]) if os.environ.get("LINGO_CATALOG") else env.LINGO / "catalog"
    for p in sorted(cat.glob("*.toml")):
        if p.stem in ("hyprbro", "known-drift") or p.stem.startswith("_"):
            continue
        own = env.ROOT / p.stem / "lingo.toml"
        if own.is_file():
            probs.add(env.tilde(p), f"component `{p.stem}` has catalog cards in two places: {env.tilde(p)} and {env.tilde(own)}; "
                      f"the component's own file ({p.stem}/lingo.toml) wins and the other must be deleted")


def check(cat=None) -> list[str]:
    cat = cat or catalog.load(use_cache=False)
    probs = Problems()
    _check_one_home(probs)
    exes = catalog.executables()
    tops = {}
    for it in cat.of_kind("command"):
        words = it["path"].split()
        if len(words) == 1 and not it.get("handler"):
            tops[it["path"]] = it
    # ---- executables <-> top-level commands
    exe_of = {p: (it.get("exe") or p) for p, it in tops.items()}
    documented_exes = set(exe_of.values())
    for it in tops.values():
        documented_exes |= set(it.get("aliases", []))
    for sub, path in exes.items():
        if sub not in documented_exes:
            probs.add(env.tilde(path), f"`bro {sub}` exists but has no [[command]] in the catalog")
    for p, it in tops.items():
        kind = (it.get("validate") or {}).get("kind")
        exe = exe_of[p]
        if it.get("planned"):
            if exe in exes:
                probs.add(it["src"], f"`bro {p}` is marked planned but {env.tilde(exes[exe])} exists now: document it for real")
            continue
        if kind == "dispatcher":
            if p not in catalog.DISPATCHER_BUILTINS:
                probs.add(it["src"], f"`bro {p}`: validate kind dispatcher, but bin/bro doesn't answer it")
            continue
        if exe not in exes:
            probs.add(it["src"], f"`bro {p}` is documented but no bro-{exe} executable exists")
            continue
        if not it.get("validate"):
            probs.add(it["src"], f"`bro {p}` has no validate spec")
    for p, it in tops.items():
        for a in it.get("aliases", []):
            if not (catalog.DISPATCHER_ALIASES.get(p) == a or catalog.DISPATCHER_ALIASES.get(a) or a in exes):
                probs.add(it["src"], f"`bro {p}` alias {a!r}: neither a dispatcher alias nor a bro-{a} executable")

    from . import grammar
    # An example that starts with no command is a sentence, and people type what the card shows them.
    known = {p.split()[0] for p in cat.commands} | documented_exes | set(exes)
    for p, it in cat.commands.items():
        for line, _why in it.get("examples", []):
            words = line.split()
            if words[:1] == ["bro"] and len(words) > 1 and words[1] not in known and grammar.resolve(words[1:], cat, fuzzy=False)[1] != "ok":
                probs.add(it["src"], f"`{line}` is an example of `bro {p}`, but no sentence matches it")

    # ---- per-command validation
    by_file: dict[str, set] = {}
    plans = []
    for p, it in tops.items():
        spec = it.get("validate") or {}
        if it.get("planned") or spec.get("kind") in (None, "dispatcher"):
            continue
        exe = exes.get(exe_of[p])
        if spec["kind"] == "source":
            files = _files(spec.get("files"), exe)
            if not files:
                probs.add(it["src"], f"`bro {p}`: no source files to validate against")
                continue
            plans.append((p, it, spec, files))
            fam = _flags_of(it)
            for c in cat.children(p, include_hidden=True):
                fam |= _flags_of(c)
                for g in cat.children(c["path"], include_hidden=True):
                    fam |= _flags_of(g)
            for f in files:
                by_file.setdefault(str(f), set()).update(fam)
        elif spec["kind"] == "argparse":
            tree = _argparse_tree(spec, it["src"], probs)
            if tree is None:
                continue
            try:
                _check_argparse(cat, p, it, tree, exe, probs)
            except Exception as e:  # noqa: BLE001
                probs.add(it["src"], f"`bro {p}`: could not check ({type(e).__name__}: {e})")
        else:
            probs.add(it["src"], f"`bro {p}`: unknown validate kind {spec['kind']!r}")
    for p, it, spec, files in plans:
        try:
            _check_source(cat, p, it, spec, files, by_file, probs)
        except Exception as e:  # noqa: BLE001 — one odd CLI must not hide the others
            probs.add(it["src"], f"`bro {p}`: could not check ({type(e).__name__}: {e})")

    # ---- references, providers, fields
    for it in cat.items:
        where = f"{it['src']} {it['id']}"
        for ref in it.get("see", []):
            if not cat.resolve(ref):
                probs.add(where, f"see {ref!r} doesn't resolve to anything")
        for coll in ("flags", "args"):
            for x in it.get(coll, []):
                v = x.get("values")
                if isinstance(v, str) and v.startswith("@") and v[1:] not in values.PROVIDERS:
                    probs.add(where, f"{coll} {x.get('name')}: unknown provider {v}")
        if it["kind"] == "command":
            if not it.get("summary"):
                probs.add(where, "no summary")
            elif len(it["summary"]) > 72:
                probs.add(where, f"summary is {len(it['summary'])} chars (keep it ≤ 72)")
            if it.get("safety") not in catalog.SAFETY:
                probs.add(where, f"safety {it.get('safety')!r} (read | changes | careful)")
            parent = " ".join(it["path"].split()[:-1])
            if parent and parent not in cat.commands and not it.get("handler"):
                probs.add(where, f"parent command `bro {parent}` is not documented")
            if len(it["path"].split()) == 1 and not it.get("hidden") and not it.get("body"):
                probs.add(where, "top-level command without a body (the reader needs the long explanation)")
        elif it["kind"] in ("concept", "component"):
            if not (it.get("body") or it.get("summary")):
                probs.add(where, "no body or summary")
        elif it["kind"] == "recipe":
            if not it.get("steps"):
                probs.add(where, "a recipe without steps")
        elif it["kind"] == "place":
            if not it.get("path"):
                probs.add(where, "a place without a path")
    # ---- phrases: slots used by `run` are filled, `run` is a real move (compiling the catalog parsed every pattern)
    for ph in grammar.phrases(cat):
        it = ph.it
        where = f"{it['src']} phrase {it.get('say', ['?'])[0]!r}"
        need = set(re.findall(r"\{(\w+)\}", it["run"]))
        for pat in ph.patterns:
            have = {v for k, v, _o in pat.toks if k == "slot"}
            if need - have:
                probs.add(where, f"pattern {pat.text!r} doesn't fill {sorted(need - have)}")
        words = [w for w in it["run"].split() if not w.startswith("{")]
        if cat.command(" ".join(words)):
            continue
        path, j = "", 0
        while j < len(words):
            nxt = (path + " " + words[j]).strip()
            if cat.command(nxt) or (not path and any(words[j] in t.get("aliases", []) for t in tops.values())):
                path = nxt
                j += 1
            else:
                break
        if not path:
            probs.add(where, f"run {it['run']!r} isn't a documented move")
        elif cat.command(path) and cat.command(path).get("planned") and not catalog.command_exists(path.split()[0]):
            probs.add(where, f"run {it['run']!r} uses a planned move")
        if it.get("risk") and it["risk"] not in catalog.SAFETY:
            probs.add(where, f"risk {it['risk']!r}")
    seen = {}
    for it in cat.items:
        if it["id"] in seen:
            probs.add(it["src"], f"duplicate id {it['id']} (also in {seen[it['id']]})")
        seen[it["id"]] = it["src"]
    check_scope(probs, phrases=cat.of_kind("phrase"))
    from . import setting_catalog, setting_parity
    if (env.ROOT / "lingo/catalog/setting-index.json").is_file():
        setting_parity.check(probs, cat, setting_catalog.load())
    return list(probs)


def _studio_all_deck_keys(pages) -> dict:
    """{full deck key: page file} for every Studio option whose effective `bro deck set` template saves with --all."""
    found = {}
    for path, page in pages:
        store = page.get("store") or {}
        for section in page.get("sections") or []:
            for opt in (section.get("options") or []) if isinstance(section, dict) else []:
                if not isinstance(opt, dict) or not isinstance(opt.get("key"), str) or opt.get("type") in ("action", "readonly"):
                    continue
                template = opt.get("set", store.get("set"))
                if (isinstance(template, list) and template[:3] == ["bro", "deck", "set"] and "--all" in template
                        and len(template) > 3 and isinstance(template[3], str)):
                    found[template[3].replace("{key}", opt["key"])] = path
    return found


def check_scope(probs, pages=None, index=None, scope=None, phrases=()):
    """Studio saves some deck keys for every deck: the deck schema must call them person-scoped, and every
    `bro set|reset AREA NAME` row that runs `deck set|unset` on a person-scoped key must say --all too."""
    from . import setting_catalog
    scope = scope or setting_catalog._scope
    if pages is None:
        pages = [(p, json.loads(p.read_text())) for p in sorted(env.ROOT.glob("*/customize/*.json"))]
    index = index or setting_catalog.load()
    keys = _studio_all_deck_keys(pages)
    for key, path in sorted(keys.items()):
        where = env.tilde(path)
        if scope(key) != "person":
            probs.add(where, f"Studio saves {key} for every deck but the deck schema does not declare it person-scoped (x-scope)")
    for area_name, data in index["areas"].items():
        if area_name == "deck":
            continue
        for row in data["keys"].values():
            for verb, command in (("set", "set"), ("reset", "unset")):
                argv = row["actions"].get(verb) or []
                if argv[:2] != ["deck", command] or len(argv) < 3:
                    continue
                key = next(word for word in argv[2:] if word != "--all")
                if (key in keys or scope(key) == "person") and "--all" not in argv:
                    probs.add(f"setting-index {area_name} {row['key']}",
                              f"Studio saves {key} for every deck but `bro {verb} {area_name} {row['key']}` saves it for one deck")
    for phrase in phrases:
        words = phrase.get("run", "").split()
        rest = [word for word in words[2:] if word != "--all"]
        if words[:2] in (["deck", "set"], ["deck", "unset"]) and rest and "--deck" not in words and "--all" not in words:
            if rest[0] in keys or scope(rest[0]) == "person":
                probs.add(f"{phrase.get('src', '?')} phrase {(phrase.get('say') or ['?'])[0]!r}",
                          f"`{phrase['run']}` saves {rest[0]} for one deck, but it is yours on every deck: add --all")


def _check_source(cat, p, it, spec, files, by_file, probs):
    text = "\n".join(f.read_text(errors="replace") for f in files)
    where = f"{it['src']} `bro {p}`"
    ignore = set(spec.get("ignore", []))
    # subcommands
    mode = spec.get("subs", "none")
    doc_subs = {c["path"].split()[-1] for c in cat.children(p, include_hidden=True)}
    if mode == "case":
        found = set(case_arms(text))
    elif mode == "case:all":
        found = set(all_case_arms(text))
    elif mode.startswith("py:"):
        lit = None
        for f in files:
            if f.suffix == ".py":
                try:
                    lit = py_literal(f.read_text(), mode[3:])
                except SyntaxError as e:
                    probs.add(where, f"{env.tilde(f)} doesn't parse: {e}")
                if lit is not None:
                    break
        found = set(lit or [])
        if lit is None:
            probs.add(where, f"no literal {mode[3:]} in {', '.join(env.tilde(f) for f in files if f.suffix == '.py')}")
    else:
        found = set()
    found = {s for s in found if not s.startswith("-") and s not in ignore and s != ""}
    for s in sorted(doc_subs - found):
        probs.add(where, f"documents `bro {p} {s}`, but the CLI has no such subcommand")
    for s in sorted(found - doc_subs):
        probs.add(where, f"the CLI has `bro {p} {s}`, the catalog doesn't document it")
    # flags: documented ones must appear; long ones found must be documented somewhere on this file family
    mine = {it["path"]: it}
    for c in cat.children(p, include_hidden=True):
        mine[c["path"]] = c
        for g in cat.children(c["path"], include_hidden=True):
            mine[g["path"]] = g
    for path, c in mine.items():
        for f in c.get("flags", []):
            n = f["name"]
            if n in IMPLICIT:
                continue
            if not re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text):
                probs.add(where, f"documents {n} on `bro {path}`, not found in {', '.join(env.tilde(x) for x in files)}")
    family = set()
    for f in files:
        family |= by_file.get(str(f), set())
    for n in sorted(accepted_flags(files)):
        if n in IMPLICIT or n in ignore or n in family:
            continue
        probs.add(where, f"the CLI accepts {n}, the catalog doesn't document it (or list it in validate.ignore)")


FLAGLIT = re.compile(r"^--?[a-zA-Z][a-zA-Z0-9-]*$")


def accepted_flags(files) -> set[str]:
    """Flags a CLI actually parses: shell case-arm patterns, python string literals that are exactly a
    flag, C string literals that are exactly a flag."""
    out = set()
    for f in files:
        text = f.read_text(errors="replace")
        if f.suffix == ".py":
            try:
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and FLAGLIT.match(node.value):
                        out.add(node.value)
            except SyntaxError:
                pass
        elif f.suffix in (".c", ".cpp", ".h", ".hpp"):
            out |= set(re.findall(r'"(--[a-z][a-z0-9-]*)"', text))
        else:
            for line in text.split("\n"):
                code = line.split(" #", 1)[0]
                for m in re.finditer(r"(?:^|;;|\bin)\s*\(?\s*([^()\n;]*?--[^()\n;]*?)\)", code):
                    for a in m.group(1).split("|"):
                        a = a.strip().strip('"').strip("'")
                        a = re.sub(r"=\*$", "", a)
                        if a.startswith("--") and FLAGLIT.match(a):
                            out.add(a)
    return {x for x in out if x.startswith("--")}


def _check_argparse(cat, p, it, tree, exe, probs):
    where = f"{it['src']} `bro {p}`"
    exe_text = exe.read_text(errors="replace") if exe else ""

    def rec(path: str, node: dict, item: dict):
        doc_subs = {c["path"].split()[-1]: c for c in cat.children(path, include_hidden=True)}
        legacy = {alias.rsplit(" ", 1)[-1]: c for c in doc_subs.values() for alias in c.get("legacy_aliases", [])
                  if alias.rpartition(" ")[0] == path}
        for name, sub in node["subs"].items():
            c = doc_subs.get(name)
            if not c and name in node["hidden"] and name in legacy:
                rec(f"{path} {name}", sub, legacy[name])
                continue
            if not c:
                probs.add(where, f"the CLI has `bro {path} {name}`, the catalog doesn't document it")
                continue
            if name in node["hidden"] and not c.get("hidden"):
                probs.add(where, f"`bro {path} {name}` is hidden in the CLI (help=SUPPRESS): mark it hidden = true")
            rec(f"{path} {name}", sub, c)
        for name in doc_subs:
            if name not in node["subs"]:
                probs.add(where, f"documents `bro {path} {name}`, but the CLI has no such subcommand")
        docf = _flags_of(item)
        for o in sorted(node["options"] - IMPLICIT):
            if o not in docf:
                probs.add(where, f"`bro {path}` has option {o}, not documented")
        for o in sorted(docf - node["options"] - IMPLICIT):
            if path == p and re.search(r"(?<![\w-])" + re.escape(o) + r"(?![\w-])", exe_text):
                continue  # handled by the wrapper script (e.g. --home DIR)
            probs.add(where, f"documents {o} on `bro {path}`, the CLI has no such option")
        npos = len(node["positionals"])
        nargs = len(item.get("args", []))
        if node["subs"]:
            npos = 0  # the subcommand positional
        if npos != nargs:
            probs.add(where, f"`bro {path}` takes {npos} positional(s) {node['positionals']}, documented {nargs}")
    rec(p, tree, it)


def main(argv=None) -> int:
    argv = list(argv or [])
    probs = check()
    cat = catalog.load(use_cache=False)
    # sentence coverage (HOUSE-STYLE 14): warnings, never a failure
    from . import coverage
    cov = coverage.lines(coverage.report(cat), full="--sentences" in argv)
    if probs:
        for x in probs:
            print("  ✗ " + x)
        print(f"lingo check: {len(probs)} problem(s)")
        print("\n".join(cov))
        return 1
    n = {k: len(cat.of_kind(k)) for k in catalog.KINDS}
    print(f"lingo check: ok — {n['command']} commands, {n['concept']} ideas, {n['key']} keys, "
          f"{n['recipe']} recipes, {n['place']} places, {n['component']} components, {len(cat.tips)} tips")
    print("\n".join(cov))
    return 0
