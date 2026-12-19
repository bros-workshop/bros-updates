"""BrOS picks: recommended choices, shown with the rainbow star (welcome/data/picks.json + LongBoard's
per-picture `pick: true`). `bro welcome picks [--json]` is the one reader other pickers can call."""
from __future__ import annotations

import json

from . import env


def load() -> dict:
    try:
        pk = json.loads((env.DATA / "picks.json").read_text())
    except (OSError, ValueError):
        pk = {"picks": {}}
    # owner components' contributions (<comp>/welcome.json) bring their own picks; Welcome's file wins on a clash
    from . import model
    for _comp, contrib in model.contributions():
        for k, v in (contrib.get("picks") or {}).items():
            pk.setdefault("picks", {}).setdefault(k, v)
    return pk


def value(pk: dict, cid: str, opt_id: str):
    p = (pk.get("picks") or {}).get(f"{cid}.{opt_id}")
    return None if p is None else p.get("value")


def collection_picks() -> list[str]:
    """Picture ids LongBoard marks as BrOS picks (wallpapers/collection.json)."""
    f = env.ROOT / "longboard" / "wallpapers" / "collection.json"
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError):
        return []
    return [f"bros:{w['id']}" for w in d.get("wallpapers", []) if w.get("pick")]


def merged() -> dict:
    pk = load()
    out = {k: v.get("value") for k, v in (pk.get("picks") or {}).items()}
    out["wallpaper.collection"] = collection_picks()
    return {"by": pk.get("by"), "read_at": pk.get("read_at"), "picks": out}
