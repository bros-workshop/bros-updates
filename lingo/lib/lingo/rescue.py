"""Rank complete catalog invocations for an unrecognized command. Never run a probe."""
import json
import os
import re
import shlex
import sys
from functools import lru_cache
from math import isfinite

from . import env


@lru_cache(maxsize=3)
def index(name):
    return json.loads((env.LINGO / 'catalog' / name).read_text())


def edit_distance(a, b, limit):
    """Bound the optimal string alignment distance, including adjacent swaps."""
    if abs(len(a) - len(b)) > limit:
        return None
    prev = list(range(len(b) + 1))
    old = prev
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            v = min(prev[j] + 1, row[-1] + 1, prev[j-1] + (x != y))
            if i > 1 and j > 1 and a[i-2] == y and b[j-2] == x:
                v = min(v, old[j-2] + 1)
            row.append(v)
        if min(row) > limit:
            return None
        old, prev = prev, row
    return prev[-1]


@lru_cache(maxsize=4096)
def similarity(left, right):
    """Cost of substituting one word, allowing swapped letters and omitted separators."""
    if left == right:
        return 0
    a, b = (word.lower().replace('_', '').replace('-', '') for word in (left, right))
    if a == b:
        return 0.08
    if min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        return 0.45
    if max(len(a), len(b)) > 48 or abs(len(a) - len(b)) > 2:
        return 1.9
    distance = edit_distance(a, b, 2)
    return 1.9 if distance is None else min(1.9, distance * 0.56)


def operand_hint(prefix, typed, rows):
    """Append one copyable suggestion to a native error. Never enter the picker."""
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{3,47}', typed):
        return ''
    matches = {}
    for argv, description in rows:
        if argv[:-1] != prefix:
            continue
        name = argv[-1]
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{2,47}', name):
            continue
        distance = edit_distance(typed.lower(), name.lower(), 1)
        if distance == 0:
            return ''
        if distance == 1:
            matches[name] = description
    if len(matches) != 1:
        return ''
    name, description = matches.popitem()
    return f"\n  1. bro {shlex.join([*prefix, name])}  — {description}"


def exact_suffix_repair(words, rows):
    """Widen spelling tolerance only for a unique match with an intact catalog suffix."""
    typed = words[0].lower()
    suffix = words[1:]
    if not suffix or any("<" in token or ">" in token for token in suffix) or not re.fullmatch(r'[a-z][a-z0-9_-]{5,47}', typed):
        return []
    candidates = {}
    for argv, desc in rows:
        move = argv[0]
        if move == typed:
            return []
        if argv[1:] != suffix or not move.startswith(typed[0]) or not 6 <= len(move) <= 48:
            continue
        if abs(len(move) - len(typed)) > 2:
            continue
        distance = edit_distance(typed, move, 3)
        if distance is not None and distance <= 3:
            candidates.setdefault(move, (argv, desc))
    return list(candidates.values()) if len(candidates) == 1 else []


def local_rows(words):
    rows = []
    if words and words[0] == 'deck':
        from .values import decks
        rows.extend((['deck', 'ride', name], 'ride this desktop deck') for name, _ in decks()
                    if not name.startswith('.') and not name.startswith('-'))
    if words[:1] == ['sound']:
        base = env.config_dir() / 'boombox-packs'
        rows.extend((['sound', 'set', 'pack', p.parent.name], 'use this sound pack')
                    for p in base.glob('*/pack.toml') if p.is_file()
                    and re.fullmatch(r'[a-z][a-z0-9-]{0,39}', p.parent.name))
    return rows


def candidate_rows(words):
    rows = list(index('rescue.json'))
    if words[:1] in (['deck'], ['sound']):
        if words[0] == 'sound':
            from .values import local_values
            rows.extend(local_values('sound packs', lambda: local_rows(words)))
        else:
            rows.extend(local_rows(words))
    for prefix, low, high, integer in index('rescue-numeric.json'):
        if words[:1] != prefix[:1]:
            continue
        for token in words[1:]:
            if not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,12})?', token):
                continue
            try:
                value = int(token) if integer else float(token)
            except ValueError:
                continue
            if isfinite(value) and low <= value <= high:
                token = str(value) if integer or value % 1 else str(int(value))
                rows.append((prefix + [token], 'set the ' + prefix[-1].replace('_', ' ').replace('.', ' ') + ' value'))
    return rows


def rank(words, rows):
    known = {argv[0] for argv, _ in rows}
    moves = {w for w in known if similarity(words[0], w) <= 0.65}
    if words[0] in known:
        moves = {words[0]}
    pool = []
    longest = []
    for argv, desc in rows:
        if argv[0] not in moves or any('<' in w or '>' in w for w in argv):
            continue
        prefix = 0
        for a, b in zip(words, argv):
            if a != b:
                break
            prefix += 1
        if prefix > len(longest):
            longest = words[:prefix]
        # Match each remaining word once. Reserve exact matches before fuzzy ones,
        # so an inserted key can't steal the value from its correct position.
        available = list(range(max(1, prefix), len(argv)))
        cost = similarity(words[0], argv[0]) - 0.3 * prefix
        unmatched = []
        for i in range(max(1, prefix), len(words)):
            match = next((j for j in available if argv[j] == words[i]), None)
            if match is None:
                unmatched.append(i)
            else:
                available.remove(match)
                cost += 0.07 * abs(match - i)
        for i in unmatched:
            if not available:
                cost += 1.95
                continue
            delta, match = min((similarity(words[i], argv[j]) + 0.04 * abs(i-j), j) for j in available)
            cost += delta
            available.remove(match)
        cost += 0.9 * len(available)
        if argv[1:3] in (['set', 'pack'], ['set', 'volume']):
            cost -= 0.1  # offer the overall settings before per-event overrides
        if len(argv) > 1 and argv[1] in ('ride', 'set') and prefix == 1:
            cost -= 0.35  # prefer applying a named value over exporting or inspecting it
        if prefix == len(words):
            cost -= 1.4  # a continuation keeps everything the user already got right
        pool.append((cost, argv, desc))
    pool.sort(key=lambda row: row[0])
    ranked = [(argv, desc) for score, argv, desc in pool if score <= pool[0][0] + 0.6]
    if longest == words and ranked and all(len(argv) > len(words) + 1 for argv, _ in ranked):
        # Show different possible keys before offering more values of a single key.
        first = {}
        for argv, desc in ranked:
            first.setdefault(argv[len(words)], (argv, desc))
        ranked = list(first.values()) + ranked
        ranked.insert(2, (['help', *longest[:2]], 'see the available command options'))
    if longest and (not pool or pool[0][0] + 0.3 * len(longest) >= 1.7):
        help_row = (['help', *longest[:2]], 'see the available command options')
        # For an unknown key, offer the complete read command before unrelated settings.
        if len(longest) == 2 and longest[1] == 'get' and len(words) == 3:
            overview = next((row for row in ranked if row[0] == longest), None)
            if overview:
                ranked.remove(overview)
                ranked.insert(0, overview)
        ranked.insert(min(2, len(ranked)), help_row)
    if len(longest) == 1 and not any(w in argv[1:] for w in words[1:] for _, argv, _ in pool):
        ranked.insert(0, (['help', *longest], 'see the available command options'))
    return longest, ranked


def checked_phrases(proposals, known):
    """Check expanded slots against the dispatch grammar, without invoking a move."""
    pending = [argv for argv, _ in proposals if tuple(argv) not in known]
    if not pending:
        return proposals
    import subprocess
    # Each proposal is passed as a count and discrete argv, including free-form values.
    script = """
        . "$1" || exit 1
        shift
        i=0
        while (( $# )); do
            n=$1; shift
            bro_usage_miss "${@:1:n}" || echo "$i"
            shift "$n"
            i=$((i + 1))
        done
    """
    args = [item for argv in pending for item in (str(len(argv)), *argv)]
    try:
        run = subprocess.run(['bash', '-c', script, 'bro', env.LINGO / 'catalog' / 'rescue.bash', *args],
                             stdout=subprocess.PIPE, text=True, check=True, timeout=0.15)
        accepted = {tuple(pending[int(i)]) for i in run.stdout.splitlines() if i.isdecimal()}
    except (OSError, subprocess.SubprocessError) as exc:
        from .misses import internal_error
        internal_error('phrase validation', exc)
        accepted = set()
    return [(argv, desc) for argv, desc in proposals if tuple(argv) in known or tuple(argv) in accepted]


def visible(word):
    return ''.join(c if c.isprintable() else '?' for c in word)


REPAIR_VALUES = {
    ("bar", "set", "profile"): "bar profile",
    ("shelf", "set", "profile"): "bar profile",
    ("lock", "set", "background"): "scene",
    ("lock", "set", "crt"): "CRT level",
    ("fx", "set", "open"): "opening effect",
    ("fx", "set", "close"): "closing effect",
    ("kickflip", "set", "backdrop"): "cube backdrop",
    ("sound", "set", "pack"): "sound pack",
    ("sound", "set", "volume"): "volume from 0 to 100",
}


def headline(words, canon, prefix, options, broken_word):
    depth = len(prefix)
    token = visible(broken_word or words[min(depth, len(words) - 1)])
    quoted = f'“{token}”'
    top = next(iter(options), ())
    if not top or top[0] == "help":
        return f"Lost me at {quoted}, bro."
    if broken_word:
        return f"Close, bro. The sentence went sideways at {quoted}."
    kind = REPAIR_VALUES.get(tuple(canon[:3]))
    if depth == len(canon):
        if kind:
            return f"Close, bro. {quoted} needs a {kind}."
        return f"Close, bro. What goes after {quoted}?"
    if canon != list(top) and sorted(canon) == sorted(top):
        first = next(i for i, (typed, expected) in enumerate(zip(canon, top)) if typed != expected)
        after = top.index(canon[first], first + 1) - 1
        return f"Right words, bro. “{visible(words[first])}” goes after “{visible(top[after])}”."
    if len(top) == len(canon) + 1 and list(top[depth + 1:]) == canon[depth:]:
        missing = "move" if depth == 1 else "key" if canon[1:2] == ["set"] else "word"
        return f"Close, bro. {quoted} needs a {missing} in front."
    if kind and depth == 3:
        return f"So close. {quoted} isn't a {kind}."
    return f"Close, bro. Try a different word for {quoted}."


def offer(words, sentence=False, dry=False, preferred=None, native_status=0):
    try:
        return _offer(words, sentence, dry, preferred, native_status)
    except BrokenPipeError:
        return native_status or 64
    except Exception as exc:
        from .misses import internal_error
        internal_error('command recovery', exc)
        print("Command recovery is unavailable. See bro help", file=sys.stderr)
        return native_status or 64


def _offer(words, sentence, dry, preferred, native_status):
    from . import misses
    if not words:
        return 64
    packed = False
    if sentence and len(words) == 1 and ' ' in words[0]:
        # Sentence launchers can supply a whole line as one argument. Split only
        # for suggestions, preserving deliberately quoted operands and normal argv.
        try:
            parts = shlex.split(words[0])
        except ValueError:
            parts = []
        if len(parts) > 1:
            words = parts
            packed = True
    aliases = {'longboard': 'deck', 'boombox': 'sound', 'drip': 'fx'}
    canon = [aliases.get(words[0], words[0]), *words[1:]]
    rows = candidate_rows(canon[:16])
    prefix, results = rank(canon[:16], rows)
    # The slot's phrase identifies the exact setting that owns the synonym.
    # Only offer complete targets already present in the runnable catalog.
    descriptions = {tuple(argv): desc for argv, desc in rows}
    synonyms = []
    for spoken, argv in index('rescue-synonyms.json'):
        if not prefix or argv[:len(prefix)] != prefix:
            continue
        remaining = ' '.join(canon[len(prefix):]).lower()
        if remaining == spoken and tuple(argv) in descriptions:
            synonyms.append((argv, descriptions[tuple(argv)]))
    if synonyms:
        results = synonyms
    # An effect plus a switch describes an opt-in, not selecting that effect
    # for every window. Resolve the switch through the catalog's boolean row.
    if len(canon) == 3 and canon[-1].lower() in ("on", "off", "true", "false"):
        from . import setting_catalog as sc
        area = sc.area(sc.load(), canon[0])
        if area:
            row = sc.key(sc.load(), area, canon[1] + "-opt-in")
            if row and "set" in row["actions"]:
                value = row["value_aliases"].get(canon[-1].lower(), canon[-1].lower())
                if value in row["values"]:
                    results.insert(0, (sc.argv_for(row, "set", value), row["summary"]))

    broken_word = None
    if packed and prefix and len(words) >= 2:
        # A phrase can start with a catalog example like "make a backup".
        # Only real commands need a route exception to start a sentence.
        from . import catalog
        first = words[0]
        if catalog.command_exists(first) or first in catalog.DISPATCHER_ALIASES or catalog.load().command(first):
            pair = f'pair {first} {words[1].lower()}'
            sentence = pair in (env.LINGO / 'catalog/routes').read_text().splitlines()
    if sentence:
        from .sentence_repair import phrase_repairs
        try:
            phrases, broken_word = phrase_repairs(words, with_edit=True)
        except Exception as exc:
            misses.internal_error('sentence suggestions', exc)
            phrases = []
        if phrases:
            results = phrases + results
    if preferred:
        argv, desc = preferred
        if not desc:
            desc = next((d for a, d in index('rescue.json') if a == list(argv)), 'run this suggested command')
        results.insert(0, (list(argv), desc))
    if sentence:
        results = checked_phrases(results, descriptions)
    display_only = False
    if not results and not prefix:
        results = exact_suffix_repair(canon, rows)
        display_only = bool(results)
    options = {}
    for argv, desc in results:
        if list(argv) == ["peace", "windows"] and not env.windows_offered():
            continue
        if not packed and list(argv) == canon:
            continue
        if '<' in desc or not desc.strip():
            desc = next((d for a, d in index('rescue.json') if a == list(argv)), 'run this suggested command')
        pieces = desc.strip().strip('.').split()
        if len(pieces) > 8:
            # Prefer the short first clause of a catalog summary.
            clause = re.split(r'[,;:(—]| \bor\b ', desc, maxsplit=1)[0].strip().split()
            pieces = clause if 3 <= len(clause) <= 8 else pieces[:8]
        if len(pieces) < 3:
            pieces = ['use', 'the', *pieces, 'option']
        options.setdefault(tuple(argv), ' '.join(pieces))
        if len(options) == 6:
            break
    from .setting_catalog import shortest
    native_options = options
    options = {}
    for argv, desc in native_options.items():
        options.setdefault(tuple(shortest(argv) or argv), desc)
    message = headline(words, canon, prefix, native_options, broken_word)
    if options:
        first = next(iter(options))
        if first[0] in ("set", "get", "reset", "try") and len(prefix) >= 2 and canon[1] in ("set", "get", "unset", "preview", "try"):
            prefix = list(first[:2])
            if len(canon) >= 3 and len(first) > 3:
                from . import setting_catalog as sc
                row = sc.key(sc.load(), first[1], canon[2])
                if row:
                    prefix.append(row["key"])
            if first[-1:] == tuple(canon[-1:]) and "needs a key in front" in message:
                message = f"Close, bro. Put “{first[0]}” before “{visible(words[0])}”."
    present(words, prefix, message,
            options, sentence=sentence, dry=dry, broken_word=broken_word, display_only=display_only)
    if native_status:
        return native_status
    if sentence:
        return 1 if preferred else 64
    move, action, *_ = [*canon, '', '']
    if move == 'deck':
        return 2
    if move == 'sound':
        return 1 if prefix[:2] == ['sound', 'set'] and len(prefix) >= 3 else 2
    if move == 'zone' and len(prefix) < 2:
        return 64
    if move == 'lock' and ((action == 'get' and len(canon) > 2)
                           or (action == 'set' and len(canon) >= 4)):
        return 2
    return 1



def present(words, prefix, message, options, sentence=False, dry=False, broken_word=None, display_only=False):
    from . import misses
    from .picker import pick
    labels = [env.products.command("bro " + visible(shlex.join(argv))) + "  — " + visible(desc)
              for argv, desc in options.items()]
    shown = env.products.command(shlex.join(["bro", *map(visible, prefix)]))
    footer = "See bro help" + shown[3:]
    i = pick(message, labels, footer, stream=sys.stderr, interactive=not (dry or display_only))
    chosen = list(options)[i] if i is not None else None
    if not dry:
        misses.record(words, list(chosen) if chosen else None, sentence=sentence, repaired_word=broken_word)
    if chosen:
        bro = str(env.ROOT / 'bin' / 'bro')
        os.execv(bro, [bro, *chosen])
