"""Only offscreen preview commands run here. Each receives a disposable Deck."""
import json
from pathlib import Path

from PIL import Image

from showoff import env, reel

GAMES = {"launcher": ("launcher", 0, 7), "shatter": ("shatter", 41.5, 11),
         "grind": ("grind:infinite", 44, 11), "night": ("night", 23.8667, 11),
         "survivors": ("survivors", 42, 11)}
MARKET = ("golden-era", "hellfire", "hackerman", "hyperborea")


def playlist(show, first, last):
    out = []
    lib = env.lib_dir()
    root = show.out / "previews"
    root.mkdir(exist_ok=True)
    deck, _, _ = reel._lb()
    # Match the panel aspect while limiting GPU readback to the preview surface.
    aspect = show.deck_size[1] / show.deck_size[0]

    def add(name, at, length, cmd, theme="golden-era", offset=0., rate=1., **extra):
        if at+length <= first or at >= last:
            return
        path = root / (theme + ".json")
        if not path.exists():
            path.write_text(json.dumps(deck.resolve(theme, use_overrides=False)))
        args = ["env", f"HYPRBRO_DECK={path}", "HYPRBRO_MOTION=full",
                *(f"{k}={v}" for k, v in extra.items()), *map(str, cmd)]
        out.append(dict(name=name, at=at, seconds=length, offset=offset, rate=rate, command=args))

    for shot in show.shots["shots"]:
        at, length = (shot["bar"]-1)*2, shot["bars"]*2
        if show.is_live(shot) or shot["kind"] == "ui":
            continue
        name = shot.get("as_clip") or shot["clip"]
        if name.startswith("boot-"):
            if name == "boot-terminal" and at < last and at+8 > first:
                out.append(dict(name="boot", at=at, seconds=8, file=str((show.a.score / "boot.mp4").resolve())))
            continue
        if at+length <= first or at >= last:
            continue
        width = 704 if name.startswith(("lock-", "unlock-", "arcade-")) else 800
        height = round(width * aspect / 2) * 2
        base = ["--size", f"{width}x{height}"]
        if name.startswith("arcade-"):
            games = [(name, at, length)]
            if name == "arcade-night":
                games = [(name, at, length-.5), ("arcade-survivors", at+length-.5, .5)]
            for game, start, duration in games:
                scene, warm, seed = GAMES[game[7:]]
                add(game, start, duration, [lib/"arcade/hyprbro-arcade", "--render", ":film:", *base,
                    "--scene", scene, "--warm", warm, "--seed", seed, "--fps", 60],
                    SDL_VIDEODRIVER="offscreen",
                    **({"ARCADE_RENDER_BOOT": 1, "ARCADE_RENDER_ENTER": 1} if scene == "launcher" else {}))
        elif name.startswith("saver-") or name == "peace-menu":
            desk = root / "desk.png"
            if not desk.exists():
                Image.open(Path(__file__).parent/"clips/desktop-golden-era.jpg").resize((width, height)).save(desk)
            args = ["--out", ":film:", *base, "--desktop", desk]
            if name == "peace-menu":
                state = root / "dropin"
                state.mkdir(exist_ok=True)
                mark = state / "wordmark.pgm"
                Image.open(show.a.score/"brand/BrOS-wordmark-cap128.png").getchannel("A").save(mark)
                (state/"entrance.conf").write_text(f"wordmark={mark}\nwordmark_ref=1080\n")
                add(name, at, length, [lib/"peaceout/hyprbro-peace", "render", *args], HYPRBRO_STATE=root)
            else:
                stars = name == "saver-starfield"
                add(name, at, length, [lib/"zone/hyprbro-zone", "render", name[6:], *args, "--scale", 1,
                    "--duration", 14 if stars else 18, "--fps", 60, "--seed", 7], offset=8.5 if stars else 1.)
        else:
            lock = [lib/"bouncer/bouncer", "render-test", "--out", ":film:", *base, "--scale", 1, "--quality", 0]
            market = [*lock, "--background", "nightmarket", "--nightmarket-walk", "true", "--nightmarket-props", "true"]
            prism = [*lock, "--background", "prism", "--prism-shape", "d20"]
            if name == "lock-nightmarket-decks":
                for i, theme in enumerate(MARKET):
                    add(name+"-"+theme, at+i, 1, [*market, "--only", "scenes"], theme, 16+i*2.5, 2.5)
            elif name == "lock-nightmarket-walk":
                add(name, at, length, [*market, "--only", "scenes"], "vaporwave", .525, 2.5)
            elif name == "lock-prism-ignite":
                add(name, at, length, [*prism, "--only", "scenes"], "vaporwave")
            elif name == "lock-zalgo-slider":
                add(name, at, length, [*prism, "--only", "slide-live", "--slide_effect", "zalgo"], "zalgo")
            elif name == "unlock-vaporwave":
                add(name, at, length, [*market, "--only", "unlock", "--capture", reel.deck_card("vaporwave")["wallpaper"]], "vaporwave")
            else:
                raise ValueError(f"Missing stage preview for {name}")
    return out
