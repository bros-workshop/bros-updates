"""The catalog: every `bro` command, idea, key, recipe and file, in one place.

Sources (TOML, format in lingo/catalog/FORMAT.md), one home per component (`bro lingo check` fails on both):
  <root>/<comp>/lingo.toml          owned by the component (once it adopts its entry)
  <root>/lingo/catalog/<comp>.toml  written by lingo until then
plus lingo/catalog/hyprbro.toml (project-wide ideas, base-config keys, cross-component recipes).
Compiled to one marshal cache ($XDG_CACHE_HOME/hyprbro/lingo/catalog.marshal) keyed on the source names and contents.
"""
from functools import lru_cache
import hashlib
import marshal
import os
import re
from pathlib import Path

from . import env

FORMAT = 1
CACHE_FORMAT = 4
KINDS = ("command", "concept", "key", "component", "recipe", "place", "phrase", "slot", "setting")
SAFETY = ("read", "changes", "careful")
_cache_mem = None


# ------------------------------------------------------------------------------------------- sources
def sources() -> list[Path]:
    """Catalog files in a stable order: hyprbro first, then components by name."""
    root = env.ROOT
    cat = Path(os.environ["LINGO_CATALOG"]) if os.environ.get("LINGO_CATALOG") else env.LINGO / "catalog"
    out, seen = [], set()
    if (cat / "hyprbro.toml").is_file():
        out.append(cat / "hyprbro.toml")
    names = set()
    for p in cat.glob("*.toml"):
        if p.stem not in ("hyprbro", "known-drift") and not p.stem.startswith("_"):
            names.add(p.stem)
    for d in root.iterdir() if root.is_dir() else []:
        if (d / "lingo.toml").is_file():
            names.add(d.name)
    for n in sorted(names):
        own = root / n / "lingo.toml"
        p = own if own.is_file() else cat / f"{n}.toml"
        if p.is_file() and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _source_bytes(path):
    try:
        return path.read_bytes()
    except OSError as error:
        raise CatalogError(f"{path}: {error}") from None


def _read_sources(paths):
    inputs = {}
    for path in paths:
        raw = _source_bytes(path)
        inputs[path] = raw, hashlib.sha256(raw).hexdigest()
    return inputs


def _stamp(inputs):
    # The install dry-run presents the same release through overlayfs with different device IDs.
    # Keep normalization relative to ROOT so linked checkouts can still share compiled catalogs.
    parts = [f"v{FORMAT}-{CACHE_FORMAT}"]
    for path, (_, digest) in inputs.items():
        name = path.relative_to(env.ROOT) if path.is_relative_to(env.ROOT) else path
        parts.append(f"{name}:{digest}")
    for path in (env.HERE / "catalog.py", env.HERE / "grammar.py",
                 env.HERE.parents[2] / "core/product-names.json", env.HERE.parents[2] / "core/lib/product_names.py"):
        parts.append(hashlib.sha256(_source_bytes(path)).hexdigest())
    # A page migration also rebuilds the setting index. Use its stamp to invalidate
    # cached help without scanning every component's Customize directory on each command.
    index = env.LINGO / "catalog/setting-index.json"
    if index.is_file():
        parts.append(str(index.stat().st_mtime_ns))
    return "|".join(parts)


# ------------------------------------------------------------------------------------------- compile
class CatalogError(Exception):
    pass


def _norm_pairs(v, where: str) -> list[list[str]]:
    out = []
    for e in v or []:
        if isinstance(e, str):
            out.append([e, ""])
        elif isinstance(e, (list, tuple)) and 1 <= len(e) <= 2 and all(isinstance(x, str) for x in e):
            out.append([e[0], e[1] if len(e) > 1 else ""])
        else:
            raise CatalogError(f"{where}: expected [\"command\", \"what it does\"], got {e!r}")
    return out


def _item(kind: str, raw: dict, comp: str, src: str) -> dict:
    it = dict(raw)
    it["kind"] = kind
    for key in ("title", "summary", "headline", "body"):     # "@hand_control" is High Five, whatever it is called later
        if isinstance(it.get(key), str) and "@" in it[key]:
            it[key] = re.sub(r"@([a-z]+(?:_[a-z]+)*)", lambda m: env.products.NAMES.get(m[1], m[0]), it[key])
    it["comp"] = raw.get("comp", comp)
    it["src"] = src
    if kind == "command":
        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            raise CatalogError(f"{src}: a [[command]] without path")
        it["path"] = " ".join(path.split())
        it["id"] = "bro " + it["path"]
        it.setdefault("title", "bro " + it["path"])
        it.setdefault("safety", "read")
        it["flags"] = [dict(f) for f in raw.get("flags", [])]
        it["args"] = [dict(a) for a in raw.get("args", [])]
    elif kind == "key":
        chord = raw.get("chord")
        if not chord:
            raise CatalogError(f"{src}: a [[key]] without chord")
        # Classic chords are stable help links. Later actions can inherit a
        # retired chord (Super+T), so identify those by action instead.
        it["id"] = "key:" + (raw["action"] if raw.get("since") else chord_id(chord))
        it.setdefault("title", chord)
    elif kind == "component":
        it["id"] = "component:" + comp
    elif kind == "phrase":
        if not raw.get("say") or not raw.get("run"):
            raise CatalogError(f"{src}: a [[phrase]] needs say = [...] and run = \"...\"")
        it["id"] = f"phrase:{comp}:{raw.get('_n', 0)}"
    elif kind == "slot":
        if not raw.get("name") or not raw.get("values"):
            raise CatalogError(f"{src}: a [[slot]] needs name and values")
        it["id"] = f"slot:{raw['name']}"
    elif kind == "setting":
        if not raw.get("key"):
            raise CatalogError(f"{src}: a [[setting]] without key")
        it["id"] = f"setting:{raw['key']}"
        it.setdefault("source", src)
    else:
        if not raw.get("id"):
            raise CatalogError(f"{src}: a [[{kind}]] without id")
        it["id"] = f"{kind}:{raw['id']}"
    it["names"] = [str(n) for n in raw.get("names", [])]
    for k in ("examples", "steps", "try"):
        if k in raw:
            it[k] = _norm_pairs(raw[k], f"{src} {it['id']} {k}")
    return it


def compile_sources(paths: list[Path], previous=None, parsed=None, inputs=None) -> dict:
    import tomllib
    items, tips, files = [], [], []
    said = []  # each phrase's compiled patterns, in the order of the phrase items
    docs = []
    if inputs is None:
        inputs = _read_sources(paths)
    for p, (raw, digest) in inputs.items():
        try:
            doc = previous.get(digest) if previous else None
            if doc is None:
                doc = tomllib.loads(raw.decode("utf-8"))
            if parsed is not None:
                parsed[digest] = doc
            docs.append((p, doc))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
            raise CatalogError(f"{p}: {e}") from None
    # slots first: a phrase in one file may use a slot another file defines
    from . import grammar
    for p, d in docs:
        for raw in d.get("slot", []):
            try:
                grammar.register_slot(_item("slot", raw, d.get("component") or p.stem, env.tilde(p)))
            except ValueError as e:
                raise CatalogError(f"{env.tilde(p)}: {e}") from None
    for p, d in docs:
        comp = d.get("component") or p.stem
        src = env.tilde(p)
        files.append({"path": str(p), "component": comp, "owned": p.name == "lingo.toml"})
        if d.get("format", FORMAT) != FORMAT:
            raise CatalogError(f"{src}: format {d.get('format')} (this lingo reads {FORMAT})")
        if comp != "hyprbro":
            head = {k: d[k] for k in ("title", "summary", "headline", "body", "group", "icon", "see", "names",
                                      "status", "dir", "primary") if k in d}
            head["title"] = env.products.named(head.get("title", comp))
            items.append(_item("component", head, comp, src))
        for kind in ("command", "concept", "key", "recipe", "place", "phrase", "slot", "setting"):
            for n, raw in enumerate(d.get(kind, [])):
                if kind == "phrase":
                    try:
                        raw = dict(raw, _n=n)
                        said.append(grammar.compile_patterns(raw.get("say", [])))
                    except ValueError as e:
                        raise CatalogError(f"{src}: {e}") from None
                items.append(_item(kind, raw, comp, src))
                if kind == "command" and raw.get("say"):
                    try:
                        phrase = {
                            "_n": f"command-{n}",
                            "run": " ".join(raw["path"].split()),
                            "say": raw["say"],
                            "theme": raw.get("theme", "other"),
                            "summary": raw.get("summary", ""),
                        }
                        said.append(grammar.compile_patterns(raw["say"]))
                    except ValueError as e:
                        raise CatalogError(f"{src}: {e}") from None
                    items.append(_item("phrase", phrase, comp, src))
        for t in d.get("tips", []):
            tips.append({"text": t, "comp": comp})
    # Help, completion and coverage still consume ordinary setting records.
    from . import setting_pages
    for path, page in setting_pages.pages():
        if page.get("contract") != 2:
            continue
        for opt in setting_pages.controls(page):
            try:
                row = setting_pages.declaration(page, opt)
            except (KeyError, ValueError) as exc:
                raise CatalogError(f"{path}: {exc}") from None
            items.append(_item("setting", row, path.parent.parent.name, env.tilde(path)))
    return {"format": FORMAT, "items": items, "tips": tips, "files": files,
            "sentences": grammar.index_sentences(said)}


def load(use_cache: bool = True) -> "Catalog":
    global _cache_mem
    if _cache_mem and env.one_command:
        return _cache_mem
    paths = sources()
    inputs = _read_sources(paths)
    stamp = _stamp(inputs)
    if _cache_mem and _cache_mem.stamp == stamp:
        return _cache_mem
    # marshal, not JSON: no json/re import on the hot path (the palette opens in < 100 ms)
    cf = env.lingo_cache() / "catalog.marshal"
    data = None
    previous = {}
    if use_cache and os.environ.get("LINGO_NO_CACHE") != "1":
        try:
            with open(cf, "rb") as f:
                # Decode the compiled catalog directly from a buffer. Reading each
                # field through the file object delays the palette's first frame.
                c = marshal.loads(f.read())
                if c.get("stamp") == stamp:
                    data = c["data"]
                    # Checkouts can share component directories by symlink.
                    # Keep public file references relative to the invoking root.
                    origins = c.get("origins", [])
                    if origins != [env.tilde(p) for p in paths]:
                        aliases = dict(zip(origins, map(env.tilde, paths)))
                        for it in data["items"]:
                            it["src"] = aliases.get(it["src"], it["src"])
                            if "source" in it:
                                it["source"] = aliases.get(it["source"], it["source"])
                        for info, path in zip(data["files"], paths):
                            info["path"] = str(path)
                else:
                    # The compiled paths are specific to this checkout, but
                    # unchanged TOML documents can be reused across rebuilds.
                    f.seek(0)
                    marshal.load(f)  # position the stream at the second record
                    previous = marshal.load(f)
        except (OSError, ValueError, EOFError, TypeError, KeyError, AttributeError):
            data = None
    if data is None:
        parsed = {}
        data = compile_sources(paths, previous, parsed, inputs)
        if use_cache and os.environ.get("LINGO_NO_CACHE") != "1" and env.env_sane()[0]:
            try:
                cf.parent.mkdir(parents=True, exist_ok=True)
                tmp = cf.with_name(cf.name + ".%d" % os.getpid())
                with open(tmp, "wb") as f:
                    marshal.dump({"stamp": stamp, "data": data, "origins": [env.tilde(p) for p in paths]}, f)
                    marshal.dump(parsed, f)
                os.replace(tmp, cf)
            except (OSError, ValueError):
                pass
    _cache_mem = Catalog(data, stamp)
    return _cache_mem


# ------------------------------------------------------------------------------------------- matching
def chord_id(chord: str) -> str:
    order = {"SUPER": 0, "CTRL": 1, "CONTROL": 1, "ALT": 2, "SHIFT": 3}
    parts = [p.strip() for p in chord.replace("+", " + ").split("+") if p.strip()]
    mods = sorted({("CTRL" if p.upper() == "CONTROL" else p.upper()) for p in parts if p.upper() in order},
                  key=lambda m: order[m])
    rest = [p.lower() for p in parts if p.upper() not in order]
    return "+".join([m.lower() for m in mods] + rest).replace(" ", "-")


_WORD = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=1 << 14)
def norm(s: str) -> str:
    from .spelling import us
    return " ".join(us(w) for w in _WORD.findall(s.lower().replace("_", "-")))


def _lev1(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein distance, early exit above limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    if limit == 1:
        if a == b:
            return 0
        if min(len(a), len(b)) > 2 and a[0] != b[0] and a[-1] != b[-1]:
            return 2  # one edit leaves the first or the last letter alone
        i = next((i for i, (left, right) in enumerate(zip(a, b)) if left != right), min(len(a), len(b)))
        if len(a) != len(b):
            short, long = (a, b) if len(a) < len(b) else (b, a)
            return 1 if short[i:] == long[i + 1:] else 2
        if a[i + 1:] == b[i + 1:]:
            return 1
        swapped = a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]
        return 1 if swapped else 2
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def score(q: str, s: str) -> int:
    """How well query q matches candidate s (both normalized). 0 = no match. Prefix > word prefix >
    substring > subsequence (with word-boundary bonuses) > one or two typos."""
    if not q or not s:
        return 0
    if s == q:
        return 1000
    if s.startswith(q):
        return 900 - min(len(s) - len(q), 99)
    words = s.split()
    qw = q.split()
    if len(qw) > 1 and all(any(w.startswith(x) for w in words) for x in qw):
        return 760 - min(len(s), 99)
    if any(w.startswith(q) for w in words):
        return 720 - min(len(s), 99)
    if q in s:
        return 600 - min(len(s), 99)
    # subsequence with bonuses
    si, total, run, last = 0, 0, 0, -2
    compact = s
    for ch in q:
        if ch == " ":
            continue
        found = compact.find(ch, si)
        if found < 0:
            total = -1
            break
        bonus = 10
        if found == 0 or compact[found - 1] in " -":
            bonus += 25
        if found == last + 1:
            run += 1
            bonus += 8 * run
        else:
            run = 0
        total += bonus
        last, si = found, found + 1
    if total > 0:
        qn = len(q.replace(" ", ""))
        if qn >= 2:
            return min(500, 150 + total * 4 // max(qn, 1) - min(len(s), 60))
    # typos (only for real words)
    if len(q) >= 4:
        most = 1 if len(q) < 6 else 2
        for w in [s] + words:
            if abs(len(w) - len(q)) <= most:
                d = _lev1(q, w, most)
                if d <= most:
                    return 300 - 60 * d
    return 0


# ------------------------------------------------------------------------------------------- catalog
class Catalog:
    def __init__(self, data: dict, stamp: str = ""):
        self.stamp = stamp
        self.items = data["items"]
        self.tips = data["tips"]
        self.files = data["files"]
        self.sentences = data["sentences"]
        self.by_id = {}
        for it in self.items:
            self.by_id.setdefault(it["id"], it)
        self.commands = {it["path"]: it for it in self.items if it["kind"] == "command"}
        self.handlers = {it["handler"]: it for it in self.commands.values() if it.get("handler")}
        self.builtin_paths = {
            path: it for it in self.handlers.values()
            for path in (it["path"], *it.get("aliases", []), *it.get("legacy_aliases", []))
        }

    # ---- lookups
    def get(self, ident: str):
        return self.by_id.get(ident)

    def of_kind(self, kind: str) -> list:
        return [it for it in self.items if it["kind"] == kind]

    def components(self) -> list:
        return self.of_kind("component")

    def command(self, path: str):
        path = " ".join(path.split())
        return self.commands.get(path) or self.builtin_paths.get(path)

    def live_commands(self, include_hidden: bool = False) -> list:
        """Commands that exist on this install (planned ones only once their executable exists)."""
        out = []
        for it in self.of_kind("command"):
            if it.get("hidden") and not include_hidden:
                continue
            if it.get("planned") and not command_exists(it["path"].split()[0]):
                continue
            out.append(it)
        return out

    def children(self, path: str, include_hidden: bool = False) -> list:
        depth = len(path.split()) if path else 0
        pre = path + " " if path else ""
        return [it for it in self.live_commands(include_hidden)
                if it["path"].startswith(pre) and len(it["path"].split()) == depth + 1]

    def top_commands(self, include_hidden: bool = False) -> list:
        return self.children("", include_hidden)

    # ---- search
    def keys_for(self, it: dict) -> list[str]:
        ks = []
        if it["kind"] == "command":
            ks.append(it["path"])
            ks += [a for a in it.get("aliases", [])]
        elif it["kind"] == "key":
            ks += [it["chord"], it.get("title", "")]
        elif it["kind"] == "component":
            ks += [it["comp"], it.get("title", "")]
        elif it["kind"] == "recipe":
            ks += [it["id"].split(":", 1)[1], it.get("task", "")]
        elif it["kind"] == "place":
            ks += [it["id"].split(":", 1)[1], it.get("thing", ""), it.get("path", "")]
        else:
            ks += [it["id"].split(":", 1)[1], it.get("title", "")]
        ks += it.get("names", [])
        return [norm(k) for k in ks if k]

    KIND_RANK = {"command": 6, "concept": 5, "component": 4, "key": 3, "recipe": 2, "place": 1}

    def search(self, query: str, kinds=None, limit: int = 12, include_hidden: bool = False) -> list:
        """[(score, item)] best first. Prefix/alias hits beat fuzzy ones; ties go to the kind rank."""
        q = norm(query)
        if q.startswith("bro "):
            q = q[4:]
        if not q:
            return []
        live = {id(it) for it in self.live_commands(include_hidden=True)}
        res = []
        for it in self.items:
            if kinds and it["kind"] not in kinds:
                continue
            if not kinds and it["kind"] in ("phrase", "slot", "setting"):
                continue
            if it["kind"] == "command" and (id(it) not in live or (it.get("hidden") and not include_hidden)):
                continue
            best, bestk = 0, ""
            for k in self.keys_for(it):
                s = score(q, k)
                if s > best:
                    best, bestk = s, k
            if best:
                res.append((best, self.KIND_RANK.get(it["kind"], 0), it, bestk))
        # an exact word that is both an idea and a move ("deck", "bail"): the idea explains more; partial
        # matches prefer moves
        exact_rank = {"concept": 7, "component": 6, "command": 5, "key": 4, "recipe": 2, "place": 1}
        res = [(s, exact_rank.get(it["kind"], 0) if (s >= 1000 or (" " not in k and " " not in q)) else r, it)
               for s, r, it, k in res]
        res.sort(key=lambda r: (-r[0], -r[1], r[2]["id"]))
        return [(s, it) for s, _r, it in res[:limit]]

    def resolve(self, ref: str):
        """A `see` reference: an id ("concept:bail", "bro send why"), a command path ("send why"), or any
        name; returns the item or None."""
        r = ref.strip()
        if r in self.by_id:
            return self.by_id[r]
        if r.startswith("bro "):
            r = r[4:]
        if command := self.command(r):
            return command
        for kind in ("concept", "component", "recipe", "place"):
            it = self.by_id.get(f"{kind}:{r}")
            if it:
                return it
        it = self.by_id.get("key:" + chord_id(r[4:] if r.startswith("key:") else r))
        if it:
            return it
        hits = self.search(r, limit=1, include_hidden=True)
        return hits[0][1] if hits and hits[0][0] >= 900 else None


# ------------------------------------------------------------------------------------------- executables
def executables() -> dict:
    """{sub: path} of every `bro <sub>` the dispatcher can run (core/libexec first, then components)."""
    root = env.ROOT
    out = {}
    for p in sorted((root / "core" / "libexec").glob("bro-*")):
        if os.access(p, os.X_OK):
            out.setdefault(p.name[4:], p)
    for p in sorted(root.glob("*/bin/bro-*")):
        if os.access(p, os.X_OK) and p.is_file():
            out.setdefault(p.name[4:], p)
    return out


_exe_cache = None


def command_exists(sub: str) -> bool:
    global _exe_cache
    if _exe_cache is None:
        _exe_cache = executables()
    return sub in _exe_cache or sub in DISPATCHER_BUILTINS


# moves the dispatcher itself answers (bin/bro), plus its aliases
DISPATCHER_BUILTINS = {"help", "version"}
DISPATCHER_ALIASES = {"deck": "longboard"}
