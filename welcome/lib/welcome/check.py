"""`bro welcome check`: every option Welcome offers must map to something real. Fails on drift.

- every `bro …` argv (set / get / try / run / journal undo shapes) names a command and flags that lingo's catalog
  documents (the catalog itself is checked against the real CLIs by `bro lingo check`), and whose executable exists;
- every option with a `source` finds its HyprBro Customize page and key, and every value Welcome offers is one of
  the page's choices (or inside its number range);
- every deck key Welcome writes exists in LongBoard's schema, or belongs to a page store / a lingo [[setting]] /
  Fit's documented keys;
- every live slider preview targets exactly the Hyprland option LongBoard maps that deck key to;
- every BrOS pick is a value its option offers;
- options that wait for a missing command say so (and light up by themselves once it exists)."""
from __future__ import annotations

import glob
import json
import os
import re
import tomllib
from pathlib import Path

from . import env, model

_CAT: dict | None = None


def catalog() -> dict:
    """{'paths': {path: {...}}, 'alias': {word: canonical}, 'exe': {top: exe}}"""
    global _CAT
    if _CAT is not None:
        return _CAT
    root = env.ROOT
    own = {Path(f).parent.name for f in glob.glob(str(root / "*" / "lingo.toml"))}
    files = sorted(glob.glob(str(root / "lingo" / "catalog" / "*.toml"))) + sorted(glob.glob(str(root / "*" / "lingo.toml")))
    paths, alias, exe = {}, {}, {}
    for f in files:
        p = Path(f)
        comp = p.stem if p.parent.name == "catalog" else p.parent.name
        if p.parent.name == "catalog" and comp in own and comp != "lingo":
            continue
        try:
            d = tomllib.loads(p.read_text())
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for c in d.get("command", []):
            path = c.get("path", "")
            if not path or path.startswith("$"):
                continue
            paths[path] = {"flags": {x["name"] for x in c.get("flags", [])}, "planned": bool(c.get("planned")),
                           "args": [a.get("name") for a in c.get("args", [])], "file": str(p)}
            if " " not in path:
                exe[path] = c.get("exe") or path
                for a in c.get("aliases", []) or []:
                    alias[a] = path
    _CAT = {"paths": paths, "alias": alias, "exe": exe}
    return _CAT


def _bin_exists(name: str) -> bool:
    root = env.ROOT
    if (root / "core" / "libexec" / f"bro-{name}").exists():
        return True
    return any(Path(x).exists() for x in glob.glob(str(root / "*" / "bin" / f"bro-{name}")))


def normalize(words: list[str]) -> list[str]:
    if not words:
        return words
    cat = catalog()
    w0 = cat["alias"].get(words[0], words[0])
    return [w0] + list(words[1:])


def find(words: list[str]):
    """Longest catalog path that prefixes words -> (path, rest)."""
    cat = catalog()
    words = normalize(words)
    for n in range(len(words), 0, -1):
        p = " ".join(words[:n])
        if p in cat["paths"]:
            return p, words[n:]
    return None, words


def cli_has(words: list[str]) -> bool:
    # Both Hello links need this one command. Read its owner's declaration
    # before paying to parse every component on the desktop's first frame.
    if _CAT is None and words == ["tutorial"]:
        owner = env.ROOT / "walkthrough"
        try:
            commands = tomllib.loads((owner / "lingo.toml").read_text()).get("command", [])
        except (OSError, tomllib.TOMLDecodeError):
            commands = []
        for command in commands:
            if command.get("path") == "tutorial" and (owner / "bin/bro-tutorial").is_file():
                return not command.get("planned")
    path, rest = find(words)
    if not path or path.split()[0] != normalize(words)[0]:
        return False
    if len(path.split()) < len(words) and not catalog()["paths"][path]["args"]:
        return False
    if catalog()["paths"][path]["planned"]:
        return False
    top = path.split()[0]
    exe = catalog()["exe"].get(top, top)
    if not (_bin_exists(exe) or _bin_exists(top)):
        return False
    # the requested words must all be in the path (a subcommand that doesn't exist is not an argument)
    return len(path.split()) >= len(words) or bool(catalog()["paths"][path]["args"])


def validate_argv(argv: list[str], where: str) -> list[str]:
    if not argv or argv[0] != "bro":
        return []                                  # plain programs (dolphin) are not checked here
    words = [a for a in argv[1:]]
    pos = [w for w in words if not w.startswith("-")]
    flags = [w.split("=", 1)[0] for w in words if w.startswith("--")]
    path, rest = find(pos)
    if not path:
        return [f"{where}: `bro {' '.join(words)}`: no such command in lingo's catalog"]
    info = catalog()["paths"][path]
    probs = []
    if info["planned"]:
        probs.append(f"{where}: `bro {path}` is only planned")
    top = path.split()[0]
    exe = catalog()["exe"].get(top, top)
    if not (_bin_exists(exe) or _bin_exists(top)):
        probs.append(f"{where}: no executable bro-{exe}")
    extra = [r for r in rest if not r.startswith("{")]
    if len(extra) > max(len(info["args"]), 0) and not any(a and a.endswith("…") for a in info["args"]):
        # more positional words than the command takes: likely a subcommand that doesn't exist
        if len(info["args"]) == 0:
            probs.append(f"{where}: `bro {path}` takes no argument but got {extra}")
    allowed = set(info["flags"])
    for n in range(1, len(path.split())):
        parent = " ".join(path.split()[:n])
        allowed |= catalog()["paths"].get(parent, {}).get("flags", set())
    for fl in flags:
        if fl not in allowed and fl != "--json":
            probs.append(f"{where}: `bro {path}` has no flag {fl} (documented: {sorted(allowed) or 'none'})")
    return probs


# ------------------------------------------------------------------------------------------------ schema
def schema_keys() -> set[str]:
    f = env.ROOT / "longboard" / "schema" / "deck.schema.json"
    try:
        s = json.loads(f.read_text())
    except (OSError, ValueError):
        return set()
    out = set()

    def walk(o, p=""):
        for k, v in (o.get("properties") or {}).items():
            q = f"{p}.{k}" if p else k
            out.add(q)
            if isinstance(v, dict) and v.get("properties"):
                walk(v, q)
    walk(s)
    return out


def lingo_settings() -> set[str]:
    out = set()
    for f in glob.glob(str(env.ROOT / "lingo" / "catalog" / "*.toml")) + glob.glob(str(env.ROOT / "*" / "lingo.toml")):
        try:
            d = tomllib.loads(Path(f).read_text())
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for s in d.get("setting", []):
            if s.get("key"):
                out.add(s["key"])
    return out


FIT_KEYS = {"cursor.style", "fit.folder_glass"}     # Fit-owned deck keys (fit/README.md "Deck keys")


def deck_key_ok(key: str) -> bool:
    if key in schema_keys() or key in lingo_settings() or key in FIT_KEYS:
        return True
    pre = key.split(".")[0]
    for pid, (page, _p) in model.pages().items():
        st = page.get("store") or {}
        if st.get("deck_key") == pre:
            return True
    return False


def longboard_mapping() -> dict:
    """deck window key -> Hyprland option, read from LongBoard's own source (hypr.py)."""
    src = (env.ROOT / "longboard" / "lib" / "longboard" / "hypr.py").read_text()
    out = {}
    for m in re.finditer(r'\("([a-z_.]+)",\s*(?:float\(|bool\()?w\["([a-z_]+)"\]', src):
        out[f"window.{m.group(2)}"] = m.group(1)
    return out


# ------------------------------------------------------------------------------------------------ model
def validate_model() -> list[str]:
    data = model.chapters()
    probs: list[str] = []
    ids = [c["id"] for c in data["chapters"]]
    for r, lst in data["routes"].items():
        for cid in lst:
            if cid not in ids:
                probs.append(f"route {r}: unknown chapter {cid}")
    from . import picks as pmod
    pk = pmod.load()
    mapping = longboard_mapping()
    for ch in data["chapters"]:
        for opt in ch.get("options", []):
            where = f"{ch['id']}.{opt['id']}"
            m = model.merged(opt)
            src = opt.get("source")
            if src:
                page, po = model.page_option(src["page"], src["key"])
                if not page:
                    probs.append(f"{where}: Customize page '{src['page']}' not found")
                elif not po:
                    probs.append(f"{where}: page '{src['page']}' has no option '{src['key']}'")
                else:
                    pvals = [c.get("value") for c in po.get("choices") or []]
                    for c in m.get("choices") or []:
                        v = c.get("value")
                        if opt.get("pool_choice") and po.get("type") == "pool" and v in ("shuffle", "none"):
                            continue
                        if pvals and not any(model._eq(v, p) for p in pvals):
                            probs.append(f"{where}: value {v!r} is not a choice of page {src['page']}.{src['key']} {pvals}")
                        if po.get("type") == "number":
                            lo, hi = po.get("min"), po.get("max")
                            if (lo is not None and v < lo) or (hi is not None and v > hi):
                                probs.append(f"{where}: {v!r} outside page range {lo}..{hi}")
                    for v in opt.get("only") or []:
                        if pvals and v not in pvals:
                            probs.append(f"{where}: only lists {v!r}, not a page choice")
            # deck keys
            keys = []
            if m.get("deck_key"):
                keys.append(m["deck_key"])
            for c in m.get("choices") or []:
                keys += list((c.get("keys") or {}).keys())
            st = m.get("store") or {}
            if src and st.get("set", [])[:3] == ["bro", "deck", "set"]:
                pre = st.get("deck_key")
                keys.append(f"{pre}.{src['key']}" if pre else src["key"])
            for k in keys:
                if k != "name" and not deck_key_ok(k):
                    probs.append(f"{where}: deck key '{k}' is not in LongBoard's schema or any owner's declared keys")
            # commands
            argvs = []
            for fld in ("set", "get", "try", "run", "set_on", "set_off"):
                if isinstance(m.get(fld), list) and m.get(fld) and isinstance(m[fld][0], str):
                    argvs.append((fld, m[fld]))
            for seq in m.get("run_seq") or []:
                argvs.append(("run_seq", seq))
            if m.get("then"):
                argvs.append(("then", m["then"]["run"]))
            if (m.get("choices_from") or {}).get("argv"):
                argvs.append(("choices_from", m["choices_from"]["argv"]))
            for c in m.get("choices") or []:
                if c.get("run"):
                    argvs.append(("choice.run", c["run"]))
            needs_cmd = (m.get("needs") or {}).get("command")
            for fld, argv in argvs:
                vals = [c.get("value") for c in m.get("choices") or []] or [None]
                for v in vals:
                    a = [str(x).replace("{value}", model._raw(v) if v is not None else "x")
                         .replace("{json}", json.dumps(v)).replace("{key}", (src or {}).get("key", "k"))
                         .replace("{deck}", "golden-era") for x in argv]
                    ps = validate_argv(a, f"{where}.{fld}")
                    if needs_cmd and ps:
                        continue                   # waits for a command that doesn't exist yet: reported below
                    probs += ps
            # the commands a pick actually produces
            if m.get("type") not in ("action",) and "local" not in m and not m.get("choices_from") \
                    and not (src and src.get("key") == "name") and m.get("missing_page") is None:
                for c in (m.get("choices") or [])[:8]:
                    try:
                        _k, cmds, _x = model.set_commands(ch["id"], opt["id"], c.get("value"), data)
                    except ValueError as e:
                        probs.append(f"{where}: {e}")
                        continue
                    for cmd in cmds:
                        ps = validate_argv(cmd, f"{where}.apply")
                        if needs_cmd and ps:
                            continue
                        probs += ps
            # live previews
            pv = opt.get("preview") or {}
            if pv.get("hypr") and m.get("deck_key"):
                want = mapping.get(m["deck_key"])
                if want != pv["hypr"]:
                    probs.append(f"{where}: preview targets {pv['hypr']} but LongBoard maps {m['deck_key']} to {want}")
            # picks
            pv_ = pmod.value(pk, ch["id"], opt["id"])
            if pv_ is not None and m.get("choices") and not m.get("choices_from") and m.get("type") != "number":
                if not any(model._eq(pv_, c.get("value")) for c in m["choices"]) and not (src and src.get("key") == "name"):
                    probs.append(f"{where}: BrOS pick {pv_!r} is not offered")
    # every pick names a real option
    opt_ids = {f"{c['id']}.{o['id']}" for c in data["chapters"] for o in c.get("options", [])}
    for k in (pk.get("picks") or {}):
        if k not in opt_ids and not k.startswith("apps."):
            probs.append(f"picks: {k} is not an option")
    return probs


def contribution_problems() -> list[str]:
    """Owner components' `<comp>/welcome.json`: placement and ids (their options are checked by validate_model)."""
    probs = []
    base = json.loads((env.DATA / "chapters.json").read_text())
    ids = {c["id"] for c in base["chapters"]}
    for comp, d in model.contributions():
        for ch in d.get("chapters") or []:
            if ch.get("id") in ids:
                probs.append(f"{comp}/welcome.json: chapter '{ch.get('id')}' already exists (extend it instead)")
            after = (ch.get("place") or {}).get("after")
            if after and after not in ids and after not in {c.get("id") for c in d.get("chapters") or []}:
                probs.append(f"{comp}/welcome.json: chapter '{ch.get('id')}' placed after unknown '{after}'")
            if not ch.get("title", {}).get("bro") or not ch.get("title", {}).get("plain"):
                probs.append(f"{comp}/welcome.json: chapter '{ch.get('id')}' needs a bro and a plain title")
        for cid in (d.get("extend") or {}):
            if cid not in ids:
                probs.append(f"{comp}/welcome.json: extends unknown chapter '{cid}'")
    return probs


def waiting() -> list[str]:
    """Options waiting for a command that doesn't exist yet (not failures: REQUESTS.md asks for them)."""
    out = []
    for ch in model.chapters()["chapters"]:
        for opt in ch.get("options", []):
            n = (opt.get("needs") or {}).get("command")
            if n and not cli_has(n.split()):
                out.append(f"{ch['id']}.{opt['id']} waits for `bro {n}`")
    return out


def apps_problems() -> list[str]:
    from . import apps
    probs = []
    cat = apps.catalog_data()
    seen = set()
    for b in cat["bundles"]:
        for it in b["items"]:
            if it["id"] in seen:
                probs.append(f"apps: duplicate id {it['id']}")
            seen.add(it["id"])
            if it.get("source") == "repo" and not it.get("packages"):
                probs.append(f"apps: {it['id']} has no packages")
    for p in cat.get("picks", []):
        if p not in seen:
            probs.append(f"apps: pick {p} is not an item")
    return probs
