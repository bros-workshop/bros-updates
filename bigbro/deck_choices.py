"""Studio's Deck picker and reversible LongBoard layers for the shared settings adapter."""
from functools import cache
from pathlib import Path

from fit.toolkit import fitapply
from longboard import cli, deck, env, optin, parked
from studio import model as studio

from controls import ROOT, INHERIT, Control, Observed, Inactive, Unavailable, document, field, index, run_owner
import words as w


def join(area, key, row, option, path):
    if not option:
        return None
    actions = row["actions"]
    save = actions.get("set")
    if area == "deck":
        if key == "name" and save == ["deck", "ride", "{value}"]:
            return DeckPicker(area, key, row, option, path)
        return None
    full = row["full_key"]
    if not full.startswith({"cursor": "cursor.", "windows": "window.", "style": "fit."}[area]):
        return None
    flags = [] if area == "windows" else ["--all"]
    if actions.get("reset") != ["deck", "unset", full, *flags]:
        return None
    if save != ["deck", "set", full, "{value}", *flags] and not (
            save == ["style", "set", full, "{value}"] and area in ("style", "cursor")
            or area == "cursor" and key in ("size", "stance") and save == ["cursor", key, "{value}"]):
        return None
    c = Layer(area, key, row, option, path)
    if c.kind in ("integer", "number"):
        return c if None not in Control.bounds(c) else None
    if c.kind == "boolean" or c.kind == "enum" and c.choices():
        return c
    return None


def supported(name):
    if any(origin != "builtin" for _, _, _, origin, _ in deck.chain(name)):
        return False
    sample = studio.deck_sample(name)
    return bool(sample and not sample["warning"] and not sample["omitted"])


def active(component):
    name = studio.saved_deck()
    if (not name or env.bailed() or parked.read() or optin.session()
            or (env.state_dir() / "hold" / component).exists() or not supported(name)):
        raise Inactive("ride")
    return name


class LongBoard(Control):
    def read(self):
        try:
            stamp = deck.review_id()
            current = active("fit" if self.area in ("cursor", "style") else "longboard")
            result = self.observe(current, stamp)
            if stamp != deck.review_id():
                raise Unavailable
            return result
        except (deck.DeckError, KeyError, TypeError, AttributeError) as exc:
            raise Unavailable from exc

    def write(self, before, value):
        if self.read() != before:
            raise Unavailable
        clear = value is INHERIT
        args = index.argv_for(self.row, "reset" if clear else "set", None if clear else self.token(value))
        if not args:
            raise Unavailable
        if self.area == "deck":
            return run_owner(args, HYPRBRO_LONGBOARD_EXPECT_RIDE=before.context)
        return run_owner(args, HYPRBRO_LONGBOARD_EXPECT_OVERRIDES=before.context)


class DeckPicker(LongBoard):
    def choices(self):
        choices = []
        for name in self.row["values"]:
            try:
                if supported(name):
                    choices.append(name)
            except (OSError, ValueError, deck.DeckError):
                continue
        return choices

    def observe(self, current, stamp):
        if current not in self.row["values"]:
            raise Inactive("ride")
        return Observed(current, current, current, stamp)

    def label(self, value):
        return title(value)

    def description(self, value):
        path, _, _ = deck.find(value, include_user=False)
        return deck.load_json(path).get("blurb", "")

    def preview(self, value):
        # Prefer Studio's resolved picture. Some older preview cards still
        # have a retired Deck name printed across the wallpaper.
        sample = studio.deck_sample(value)
        picture = Path(sample.get("picture") or "")
        if not (picture.is_file() and picture.resolve().is_relative_to(ROOT)):
            picture = cli._preview_image(value)
        if picture and picture.resolve().is_relative_to(ROOT):
            return dict(image=picture.resolve().as_uri(), swatches=sample.get("colors", [])[:7])
        return {}


@cache
def title(name):
    path, _, _ = deck.find(name, include_user=False)
    return deck.load_json(path).get("title", name)


class Layer(LongBoard):
    @property
    def owner_key(self):
        return self.row["full_key"]

    def bounds(self):
        lo, hi = super().bounds()
        if self.id == "cursor.size":
            cfg = document(env.deck_file()).get("cursor", {})
            hi = fitapply.cursor_size({"cursor": {**cfg, "size": hi}})
        return lo, hi

    def observe(self, current, stamp):
        key = self.owner_key
        layers = deck.read_overrides()
        shared = self.area != "windows"
        specific = layers["decks"].get(current, {})
        if shared and field(specific, key)[1] and key not in deck.SYSTEM_FONTS:
            raise Inactive("local")
        layer = layers["all"] if shared else specific
        saved, present = field(layer, key)
        if self.id == "style.color-scheme" and saved == "deck":
            raise Inactive("local")  # Fit clears a shared choice when asked to follow the Deck.
        riding = document(env.deck_file())
        value = self.checked(deck.get_path(riding, key))
        if value != self.checked(deck.get_path(deck.resolve(current, overrides=layers), key)):
            raise Unavailable
        underlying = value
        if present:
            saved = self.checked(saved)
            if value != saved:
                raise Inactive("local")
            deck.unset_path(layer, key)
            underlying = self.checked(deck.get_path(deck.resolve(current, overrides=layers), key))
        return Observed(value, saved if present else INHERIT, underlying, stamp, title(current))

    def checked(self, value):
        # Fit stores an integral point size as a JSON float.
        if self.kind == "integer" and type(value) is float and value.is_integer():
            value = int(value)
        if self.kind in ("integer", "number") and type(value) not in (float, int):
            raise Unavailable
        return self.validate(value)

    def label(self, value):
        if self.id.startswith("windows.opacity-"):
            return w.OPACITY.format(value=value * 100)
        if self.id == "cursor.size":
            return w.PIXELS.format(value=value)
        if unit := self.option.get("unit"):
            return f"{value}{unit}"
        return super().label(value)

    def preview(self, value):
        if self.id == "cursor.size":
            image = super().preview(value)
            if image:
                # Fit draws five equal cells around y=260 in decision_previews.py.
                index = next(i for i, item in enumerate(self.option["choices"]) if item["value"] == value)
                image["pointerX"] = 64 + 128 * index
            return image
        if self.id in ("style.font-ui-size", "style.font-mono-size"):
            mono = self.key == "font-mono-size"
            return dict(fontSize=value, mono=mono, sample=w.MONO_SAMPLE if mono else w.FONT_SAMPLE)
        if self.id in ("windows.opacity-active", "windows.opacity-inactive", "windows.rounding", "windows.border"):
            return dict(window=self.key, value=value)
        return super().preview(value)
