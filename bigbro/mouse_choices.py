"""Fluid owns the saved effect, per-effect parameters, renderer file and reload."""
import subprocess

from fluid.lib import mouse
from controls import Control, Observed, INHERIT, Inactive, Unavailable, document, env


class MouseEffect(Control):
    def choices(self):
        cat = mouse.catalog()
        return [v for v in super().choices() if v in cat and self.details(v)]

    def coerce(self, value):
        return "default" if value == "default" else super().coerce(value)

    def read(self):
        root = mouse.plasma.state_dir()
        if (not (root / "installed/fluid").exists() or (root / "bailed").exists()
                or (root / "hold/fluid").exists() or mouse.build_has_effects() is not True
                or document(env.rig_file()).get("tier") == "potato"):
            raise Inactive("fluid")
        if mouse.plasma.live_allowed() and subprocess.run(
                ["systemctl", "--user", "is-active", "--quiet", mouse.plasma.UNIT],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3).returncode:
            raise Inactive("fluid")
        # Construct a snapshot only. Opening the writer here would run recovery.
        snapshot = mouse.effect_store.Writer(mouse, mouse.catalog())
        if snapshot.pending.exists() or not snapshot.deck or not snapshot.deck.get("plasma", {}).get("enabled", True):
            raise Inactive("fluid")
        saved = snapshot.before["effect"]
        default = mouse.paired(snapshot.deck, snapshot.cat)
        if default not in self.choices() or saved is not None and saved not in self.choices():
            raise Unavailable
        return Observed(saved or default, saved or INHERIT, default, snapshot.revision("effect"),
                        mouse.deck_name(snapshot.deck))

    def write(self, before, value):
        if self.read() != before:
            raise Unavailable
        try:
            with mouse.effect_store.writer(mouse, mouse.catalog()) as edit:
                edit.check("effect", before.context)
                result = edit.commit(dict(edit.before, effect=None if value is INHERIT else self.validate(value)))
        except mouse.effect_store.Conflict as error:
            raise Unavailable from error
        except mouse.plasma.Problem as error:
            raise ValueError from error
        return not mouse.plasma.live_allowed() or result.startswith(("live now", "already like that"))

    def confirmed(self, observed):
        fresh = mouse.effect_store.Writer(mouse, mouse.catalog())
        expected = mouse.render(fresh.cat, fresh.before, fresh.deck)
        return (not fresh.pending.exists() and fresh.revision("effect") == observed.context
                and fresh.original == (expected.encode() if expected is not None else None))
