"""Rank near-misses against the phrasebook without running the resulting commands."""
from collections import defaultdict
from functools import lru_cache
from types import SimpleNamespace

from . import catalog, grammar

# A recovery suggestion needs a verified value for every slot. A free-text
# catch-all can turn an unrelated typo into a misleading setter or app action.
FREE_SLOTS = {"app", "soundapp", "word", "rest", "thing", "task", "text", "font", "spoken", "list", "csv"}

# Words that turn a request around. Without them "cancel the restart" would be offered as a restart.
TURNS = {"not", "never", "no", "cancel", "stop", "abort", "quit", "revert", "undo", "unless", "if", "except", "without",
         "instead"}


def _variants(word):
    """One-deletion signatures also catch adjacent transpositions."""
    yield word
    if 3 <= len(word) <= 32:
        for i in range(len(word)):
            yield word[:i] + word[i + 1:]


def _index(cat):
    if not hasattr(cat, "_sentence_repair_index"):
        exact = defaultdict(set)
        patterns = []
        for phrase in grammar.phrases(cat):
            for pattern in phrase.patterns:
                literals = {w for kind, alts, _ in pattern.toks if kind == "lit"
                            for alt in alts for w in alt.split() if w not in grammar.FILLER}
                if literals and not any(kind == "slot" and value in FREE_SLOTS
                                        for kind, value, _ in pattern.toks):
                    for word in literals:
                        exact[word].add(len(patterns))
                    patterns.append((phrase, pattern))
        by_signature = defaultdict(set)
        for word, ids in exact.items():
            for signature in _variants(word):
                by_signature[signature].update(ids)
        cat._sentence_repair_index = by_signature, patterns
    return cat._sentence_repair_index


def _align(pattern, words, filler, distance, slot, careful=False):
    """Find a full alignment with a two-point repair budget and at least one literal match."""
    def left_out(word):
        # "restart the bar" is not a restart: a careful command never comes from leaving a word out.
        return 0 if word in filler else 9 if careful or word in TURNS else 2

    @lru_cache(maxsize=None)
    def visit(ti, wi, budget):
        if ti == len(pattern.toks):
            stray = [w for w in words[wi:] if w not in filler]
            cost = sum(map(left_out, stray))
            return (cost, 0, (), stray[0] if stray else None) if cost <= budget else None

        kind, value, optional = pattern.toks[ti]
        choices = []

        def add(t, w, cost=0, matched=0, slots=(), edit=None):
            if cost <= budget:
                rest = visit(t, w, budget - cost)
                if rest is not None:
                    choices.append((cost + rest[0], matched + rest[1], slots + rest[2], edit or rest[3]))

        if optional:
            add(ti + 1, wi)
        if wi < len(words):
            add(ti, wi + 1, left_out(words[wi]), edit=None if words[wi] in filler else words[wi])
        if kind == "lit":
            for alt in value:
                literal = alt.split()
                segment = words[wi:wi + len(literal)]
                matched = sum(w not in grammar.FILLER for w in literal)
                if segment == literal:
                    add(ti + 1, wi + len(literal), matched=matched)
                elif len(segment) == len(literal) == 1:
                    typed, expected = segment[0], literal[0]
                    limit = 2 if min(len(typed), len(expected)) >= 7 else 1
                    if len(expected) >= 3:
                        cost = distance(typed, expected, limit)
                        if cost <= limit:
                            add(ti + 1, wi + 1, cost, matched, edit=typed)
                add(ti + 1, wi, 0 if not matched else 2)
        else:
            _, max_words = grammar.SLOTS[value]
            for end in range(wi + 1, min(len(words), wi + max_words) + 1):
                match = slot(value, wi, end)
                if match:
                    resolved, exact = match
                    add(ti + 1, end, 0 if exact else 1, slots=((value, resolved),),
                        edit=None if exact else " ".join(words[wi:end]))
        return min(choices, key=lambda item: (item[0], -item[1]), default=None)

    return visit(0, 0, 2)


def description(cat, phrase, argv):
    if phrase.summary:
        return phrase.summary
    for n in range(len(argv), 0, -1):
        node = cat.command(" ".join(argv[:n]))
        if node and node.get("summary"):
            return node["summary"]
    return "Run the corrected command"


def phrase_repairs(words, cat=None, *, with_edit=False):
    """Return up to five complete suggestions, optionally with the first repaired word."""
    if sum(map(len, words)) > 512:
        return ([], None) if with_edit else []
    normalized = grammar.normalize(words)
    if len(normalized) > 20:
        return ([], None) if with_edit else []
    cat = cat or catalog.load()
    from .say import risk_of
    index, patterns = _index(cat)
    candidates = set()
    for word in normalized:
        if word not in grammar.FILLER:
            for variant in _variants(word):
                candidates.update(index.get(variant, ()))
    ranked = {}
    raw = " ".join(words)
    distance = lru_cache(maxsize=None)(catalog._lev1)
    filler = {w for w in normalized if w in grammar.FILLER or distance(w, "please", 1) <= 1}

    @lru_cache(maxsize=None)
    def slot(name, start, end):
        return grammar.SLOTS[name][0](normalized[start:end])

    for i in candidates:
        phrase, pattern = patterns[i]
        result = _align(pattern, normalized, filler, distance, slot)
        if result and result[0] >= 2 and risk_of(cat, SimpleNamespace(phrase=phrase, argv=phrase.run.split())) == "careful":
            result = _align(pattern, normalized, filler, distance, slot, careful=True)
        if result is None or not result[1]:
            continue
        cost, matched, slots, edit = result
        argv = tuple(phrase.command(grammar._raw_case(dict(slots), raw)))
        rank = (cost, -matched, i)
        if argv and (argv not in ranked or rank < ranked[argv][0]):
            ranked[argv] = rank, description(cat, phrase, argv), edit
    top = sorted(ranked.items(), key=lambda row: row[1][0])[:5]
    repairs = [(list(argv), details[1]) for argv, details in top]
    return (repairs, top[0][1][2] if top else None) if with_edit else repairs
