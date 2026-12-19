#!/usr/bin/env python3
"""Assemble a local review for an existing Little Bro audition and designer study tree."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np

from bruddy_audition import BANK, FLOAT, PLAYBACK, RATE, RECIPES, drifting, floating, read, write
from bruddy_foley import PREFERRED, SHIPPING_LEVEL, group
from render_bruddy import ALTERNATES, APPLIED_AS_ASKED, BED, CHANGED

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/review"))
from review import build

# Raw contact names from the designer's markers. Only an actual corresponding
# movement gets a study, even if another clip could look superficially similar.
STUDIES = {
    "step-floor": ("walk", ("heel_n", "heel_f"), None),
    "step-ledge": ("reach_ledge", ("foot_plant_f", "foot_plant_n"), None),
    "jump": ("reach_ledge", ("toe_off",), None),
    "ledge-catch": ("reach_ledge", ("catch_hands",), None),
    "mantle": ("reach_ledge", ("knee_hook_f", "leg_swing_n"), None),
    "land-edge": ("wall_kick", ("land_feet",), None),
    "sit": ("camp_sit", ("hips_land",), None),
    "float": ("float_drift", ("drift_start",), None),
    "float-hover": ("float_hover", (), None),
    "wall-walk": ("wall_walk", ("wall_plant_n", "wall_plant_f"), None),
    "warm-hands": ("fx_hellfire_warm", ("rub",), 1),
    "petal-catch": ("fx_sakura_catch", ("catch_n",), None),
}
NAMES = {"jump":"Jump takeoff","sit":"Sit down","stand":"Stand up","step-floor":"Floor step",
         "step-ledge":"Ledge step","land-soft":"Soft landing","land-edge":"Window-edge landing",
         "sack-kick":"Hacky sack kick","sack-catch":"Hacky sack catch","sack-drop":"Hacky sack drop",
         "board-roll":"Longboard roll","board-push":"Longboard push","board-scrape":"Longboard scrape",
         "board-stop":"Longboard stop","board-out":"Longboard out","board-away":"Longboard away",
         "fold-out":"Magic fold out","fold-in":"Magic fold in","phone-type":"Phone typing",
         "wall-walk":"Wall walk","warm-hands":"Warm hands at Hellfire","petal-catch":"Catch a petal"}
# What each revision changed, in the owner's terms.
REVISED = {
    "step-floor": "Rounder and duller: the attack takes a little longer and the upper mids are about half what they were. "
                  "Also 1.5 dB quieter. Built on your Take 2. The three takes still rotate evenly.",
    "mantle": "Softer attack and less upper-mid rustle. Built on your Take 1.",
    "step-ledge": "Longer, lower and softer, with less ring. The padded contact comes first and a short scuff follows. Built on your Take 3.",
    "petal-catch": "Almost nothing: about 9 dB quieter, shorter, with a very slow start and no tone left in it, "
                   "only a little air. Built on your Take 2.",
    "sack-kick": "A new try: a soft sewn-linen bag with a few beans inside. The foot sinks in, the linen folds, "
                 "the beans answer. The contact is about as firm as the window-edge landing you loved. "
                 "If it still misses, this is the first one to record: press R.",
    "sack-drop": "The same linen and beans, landing and settling.",
    "bounce": "A padded, rubbery rebound. A soft squash you can place, then the spring back rising as it lets go.",
    "float": "A short lift, then air that stays with him until he stops, with a swell on each of the three bobs. "
             "Key 4 is the hover loop.",
}
LEVEL_NOTES = {"gentle": "proposed · 2 dB under Clear", "hushed": "5 dB under Clear", "clear": "as loud as the master"}
# Each pass names its review, so the page's saved file is never mistaken for another's.
PASS = 4
ORDINALS = {2: "Second", 3: "Third", 4: "Fourth", 5: "Fifth"}
# Said in the owner's terms on the carried answer of a cue that changed as he asked.
APPLIED_NOTES = {"float": "It is now 1.5 dB softer, as you asked.",
                 "wall-walk": "You picked your sticky plop for the wall walk, and it is now the wall walk in the bank."}


def assert_page_applies_no_gain(document, html):
    """The page only selects files. Nothing in the manifest or the page scales a level."""
    def keys(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield key
                yield from keys(value)
        elif isinstance(node, list):
            for value in node:
                yield from keys(value)

    bad = [key for key in keys(document) if {"volume", "gain", "db"} & set(re.split(r"[^a-z0-9]+", key.lower()))]
    assert not bad, f"The manifest carries a level field: {bad}"
    sets = re.findall(r"\bvolume\s*=\s*([^;,\n)]*)", html)
    assert all(value.strip() == "1" for value in sets), f"The page sets media volume: {sets}"
    assert "createGain" not in html and "GainNode" not in html, "The page builds a gain stage"


def cmd(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True).stdout


def duration(path):
    return float(cmd("ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "default=noprint_wrappers=1:nokey=1", str(path)).strip())


def context_source(study, name, assets):
    clip, events, limit = STUDIES[name]
    studies = study / "studies"
    files = list(studies.rglob(clip + ".gif"))
    golden = [file for file in files if file.parent.name=="golden"]
    candidates = golden or files
    if not candidates:
        raise FileNotFoundError(f"No rendered study for {clip}.")
    source = max(candidates,key=lambda file:(file.stat().st_mtime_ns, str(file)))
    data = json.loads((study / "work/bruddy/src/terrain-clips" / (clip + ".json")).read_text())
    if data.get("steps") or data.get("wall"):
        # Use the study's actual stage length and authored timing algorithm.
        script = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
                  "from study import authored,journey;"
                  "name=sys.argv[2];print(json.dumps(authored.markers(name,*journey(name),72)))")
        markers = json.loads(cmd(sys.executable, "-B", "-c", script, str(study / "tools"), clip))
    else:
        markers = [(m["t"], m["name"]) for m in data.get("markers", ())]
    times = [float(t) for t, event in markers if event in events][:limit]
    if events and not times:
        raise ValueError(f"No named contacts for {name} in {clip}.")
    source_id = hashlib.sha256(source.read_bytes()).hexdigest()[:10]
    video = assets / f"{clip}-{source_id}-study.webm"
    if not video.exists() or not video.stat().st_size:
        # The study renderer stores 30 ms GIF frames for a 30 fps source.
        # Restore its original timebase, including the final pose hold.
        cmd("ffmpeg", "-nostdin", "-v", "error", "-y", "-ignore_loop", "1", "-i", str(source),
            "-vf", "setpts=10/9*PTS,fps=30,scale=600:-2:flags=neighbor,format=yuv420p", "-an",
            "-c:v", "libvpx-vp9", "-cpu-used", "4", "-crf", "30", "-b:v", "0", str(video))
    return video, times, events


def mux(video, sounds, output):
    """Lay each (seconds, samples) pair under the study at its authored time."""
    span = round(duration(video) * RATE)
    synced = np.zeros(span)
    for at, sample in sounds:
        start = round(at * RATE)
        stop = min(span, start + len(sample))
        if stop > start:
            synced[start:stop] += sample[:stop-start]
    temp = output.with_suffix(".sync.wav")
    try:
        write(temp, synced)
        cmd("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-i", str(temp),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "libopus",
            "-b:a", "96k", str(output))
    finally:
        temp.unlink(missing_ok=True)


def float_beats(study):
    """The designer's float_drift beats, from drift_start, as the bed's cruise, swell and stop."""
    clip = json.loads((study / "work/bruddy/src/terrain-clips/float_drift.json").read_text())
    names = {"drift_cruise": "cruise", "drift_swell": "swell", "drift_stop": "stop"}
    start = next(m["t"] for m in clip["markers"] if m["name"] == "drift_start")
    return tuple((round(m["t"]-start, 3), names[m["name"]]) for m in clip["markers"] if m["name"] in names)


def heard(path):
    """A bank take at the gain the desktop would play it."""
    return read(path) * PLAYBACK


def footfalls(paths, times, first):
    """Alternate the three takes across a run of contacts, starting at one of them."""
    return [(at, heard(paths[(first + i) % len(paths)])) for i, at in enumerate(times)]


def envelope(path):
    samples = read(path)
    peaks = [float(np.max(np.abs(x))) for x in np.array_split(samples, 32)]
    return [round(p/max(peaks),3) for p in peaks] if max(peaks) else [0]*32


def assemble(audition, study, prior=None):
    media = audition / "review-media"
    media.mkdir(exist_ok=True)
    fingerprint = hashlib.sha256((audition / "bank-sha256.txt").read_bytes()).hexdigest()[:12]
    for row in (audition / "bank-sha256.txt").read_text().splitlines():
        digest, name = row.split()
        if hashlib.sha256((BANK / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Audition build differs from the repository bank: {name}")
    briefs = {}
    listing = audition / "recording-briefs.md"
    for line in (listing if listing.exists() else audition / "README.md").read_text().splitlines():
        if line.startswith("| `"):
            _, name, _, recipe, _ = line.split("|")
            briefs[name.strip().strip("`")] = recipe.strip()
    if not set(RECIPES) <= briefs.keys() or "board-roll" not in briefs:
        raise ValueError("The audition's recording briefs do not cover every cue.")
    if float_beats(study) != FLOAT:
        raise ValueError("The storyboard float no longer follows the designer's float_drift beats.")
    items = []
    carried = {}
    if prior is not None:
        if prior["version"]!=1 or not prior["review_id"].startswith("bruddy-foley") or prior["build"]==fingerprint:
            raise ValueError("Expected a completed review of the previous Little Bro bank.")
        # Answers stay with the sound they were given to. An earlier pass's
        # carried answers come along unless that cue has changed since, except
        # where it changed exactly as the owner asked: those stand.
        earlier = prior.get("carried", {})
        carried = {"build":prior["build"],"items":{},"choices":dict(earlier.get("choices", {})),"builds":{}}
        for source, answers in ((earlier.get("build"), earlier.get("items", {})), (prior["build"], prior["items"])):
            for ident, answer in answers.items():
                if ident in RECIPES or ident == "board-roll":
                    if ident not in CHANGED or ident in APPLIED_AS_ASKED:
                        carried["items"][ident] = dict(answer)
                        carried["builds"][ident] = source
                        if ident == "wall-walk":
                            # His "loved" belongs to the wall walk he heard then, which is
                            # now the unused alternate. The bank cue is his pick of the plop.
                            carried["items"]["wall-walk-previous"] = dict(answer)
                            carried["builds"]["wall-walk-previous"] = source
                            carried["items"][ident] = {"pick": "sticky-plop", "note": APPLIED_NOTES[ident] +
                                " Your earlier loved verdict stays with the previous wall walk (wall-walk-previous), "
                                "which is no longer in the bank."}
                        elif ident in APPLIED_AS_ASKED:
                            carried["items"][ident]["note"] = (answer.get("note", "").strip() + " [" + APPLIED_NOTES[ident] + "]").strip()
                elif ident.endswith("-character"):
                    carried["choices"][ident] = answer
        carried["applied_as_asked"] = {ident: APPLIED_NOTES[ident] for ident in sorted(APPLIED_AS_ASKED & carried["items"].keys())}
        carried["overall"] = prior.get("overall", {})
    timeline = [{"seconds":float(at),"cue":cue} for at, cue in
                (row.split("\t") for row in (audition / "scoresheet.tsv").read_text().splitlines()[1:])]
    ordered = list(dict.fromkeys(beat["cue"] for beat in timeline))
    ordered += [name for name in (*RECIPES,"board-roll") if name not in ordered]
    for name in ordered:
        if prior is not None and (name not in CHANGED or name in APPLIED_AS_ASKED):
            continue
        entry = {"id":name,"kind":"item","title":NAMES.get(name,name.replace("-"," ").capitalize()),
                 "group":group(name).removeprefix("bruddy-").capitalize(),"takes":[],"recording":briefs[name]}
        if name in PREFERRED:
            entry["preferred"]=str(PREFERRED[name])
        if prior is not None and name in REVISED:
            entry["description"]=REVISED[name]
        elif name=="phone-type":
            entry["description"]="One soft key contact. The action sets the spacing between keys."
        elif name=="board-roll":
            entry["description"]="Your soft-rubber and wood-deck blend, with more midrange for laptop speakers."
        if name=="sack-kick":
            entry["description"]=entry.get("description","")+" Recording: "+briefs[name]
        study_info = context_source(study,name,media) if name in STUDIES else None
        if study_info:
            _, times, events = study_info
            entry["context_label"] = "Designer study · " + ", ".join(word.replace("_"," ") for word in events)
            entry["markers"] = times
            if name=="float":
                entry["context_label"] = "Designer study · drift start, cruise, three swells, stop"
        paths = [BANK / f"{name}-{i}.wav" for i in (1,2,3)]
        for i in range(1,4):
            wav = media / f"{name}-{i}.wav"
            if name=="board-roll":
                parts=read(audition / "cues/board-roll.wav")
                start=round((i-1)*3.35*RATE)
                write(wav,parts[start:start+3*RATE])
            elif name=="float":
                # The whole gesture: lift, cruise, three bob crests and the stop.
                write(wav,floating(paths[i-1],BANK / f"{BED}-{i}.wav")*PLAYBACK)
            else:
                write(wav,heard(paths[i-1]))
            take={"id":str(i),"label":f"Take {i}","audio":f"review-media/{wav.name}","wave":envelope(wav)}
            if study_info:
                out=media / f"{name}-{i}.webm"
                if name=="float":
                    sounds=[(study_info[1][0],read(wav))]
                elif name in {"step-floor","step-ledge","mantle","wall-walk"}:
                    sounds=footfalls(paths,study_info[1],i-1)
                else:
                    sounds=[(at,read(wav)) for at in study_info[1]]
                mux(study_info[0],sounds,out)
                take["context"]=f"review-media/{out.name}"
            entry["takes"].append(take)
        if name=="float":
            # The hover has no beats. The bed holds under the loop and lets go at its end.
            video,_,_=context_source(study,"float-hover",media)
            wav=media / "float-hover.wav"
            write(wav,drifting(BANK / f"{BED}-1.wav",((0,"hover"),(duration(video)-.45,"stop")),duration(video))*PLAYBACK)
            out=media / "float-hover.webm"
            mux(video,[(0,read(wav))],out)
            entry["takes"].append({"id":"hover","label":"Hover","audio":f"review-media/{wav.name}",
                                   "wave":envelope(wav),"context":f"review-media/{out.name}"})
        items.append(entry)
    for (name, character), _ in ALTERNATES.items():
        if f"{name}-character" in carried.get("choices", {}):
            continue  # already chosen: the pick is now the cue itself
        if name not in STUDIES:
            raise ValueError(f"No study to hear {name} against.")
        video, times, events = context_source(study,name,media)
        takes=[]
        for ident,label,stem in (("current","As it is now",None),(character,character.replace("-"," ").capitalize(),character)):
            paths=[BANK / f"{name}-{i}.wav" if stem is None else audition / f"alternatives/{name}-{stem}-{i}.wav" for i in (1,2,3)]
            sounds=[(at,(heard(path) if stem is None else read(path))) for at,path in zip((0,.44,.88,1.32),(*paths,paths[0]))]
            wav=media / f"{name}-{ident}-steps.wav"
            line=np.zeros(round(1.6*RATE))
            for at,sample in sounds:
                line[round(at*RATE):round(at*RATE)+len(sample)]+=sample
            write(wav,line)
            out=media / f"{name}-{ident}-steps.webm"
            mux(video,[(at,(heard(paths[i%3]) if stem is None else read(paths[i%3]))) for i,at in enumerate(times)],out)
            takes.append({"id":ident,"label":label,"audio":f"review-media/{wav.name}","wave":envelope(wav),
                          "context":f"review-media/{out.name}"})
        items.append({"id":f"{name}-character","kind":"choices","title":NAMES.get(name,name)+" character",
                      "group":group(name).removeprefix("bruddy-").capitalize()+" · Compare","takes":takes,
                      "context_label":"Designer study · " + ", ".join(word.replace("_"," ") for word in events),
                      "description":"The one you loved beside your sticky-plop idea, one footfall per wall plant, at the "
                                    "same loudness. The plop is darker and rounder. The loved one stays unless you pick the other."})
    said = {"quiet": "You said Soft was too soft and that about 2 dB lower than Clear would be right. Gentle is that: 2 dB under Clear. ",
            "music": "You picked the 12 dB lower take and could not hear a difference between the three, and said the bros "
                     "would want less music. The new steps are 5, 2 and 0 dB under Clear. "}
    for mode,title,what in (
            ("quiet","A day with Little Bro · Quiet","Little Bro alone in a quiet room, at your usual laptop volume. Is he there without leaning in? "
             "Gentle comes first and is the proposal."),
            ("music","A day with Little Bro · Music","The same two minutes with the music on. He should stay under it, noticed in the gaps. "
             "Gentle comes first and is the proposal.")):
        takes=[]
        for level in ("gentle","hushed","clear"):
            relative=f"day-with-bruddy-{mode}-{level}.wav"
            takes.append({"id":level,"label":f"{level.capitalize()} · {LEVEL_NOTES[level]}",
                          "audio":relative,"wave":envelope(audition/relative)})
        items.append({"id":f"mix-{mode}","kind":"mix","title":title,"group":"Whole set","timeline":timeline,
                      "description":said[mode]+what+" Keys 1 to 3 switch level at the same moment and K keeps one.",
                      "preferred":SHIPPING_LEVEL,"best_label":"Use this level","takes":takes})
    document={"version":1,"id":f"bruddy-foley-pass{PASS}","title":"Little Bro foley","build":fingerprint,
              "overall":{"level":True,"level_label":SHIPPING_LEVEL.capitalize(),"approval":True},"items":items}
    if carried:
        document["carried"] = carried
        document["title"] = f"Little Bro foley · {ORDINALS[PASS]} pass"
        document["note"] = (
            "Four things this time. The floor step is rounder and quieter, the petal is almost nothing, and the two "
            "mixes come at three new levels: Hushed, Gentle and Clear. Gentle is the proposal. Every earlier answer "
            "is carried forward. The float is now 1.5 dB softer, as you asked. The wall walk is now your sticky plop, as "
            "you picked, and your loved verdict stays with the previous wall walk, which is no longer in the bank.")
    manifest=audition / "review-manifest.json"
    manifest.write_text(json.dumps(document,ensure_ascii=False,indent=2)+"\n")
    build(manifest,audition / "review.html")
    assert_page_applies_no_gain(document,(audition / "review.html").read_text())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audition",type=Path)
    parser.add_argument("designer_study",type=Path)
    parser.add_argument("--prior-review", type=Path)
    args=parser.parse_args()
    prior=json.loads(args.prior_review.read_text()) if args.prior_review else None
    assemble(args.audition.resolve(),args.designer_study.resolve(),prior)


if __name__=="__main__":
    main()
