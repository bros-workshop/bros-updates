"""tools/testguard run python3 -IB bigbro/test/t_battery.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from lingo import stats
import battery
import words as w


def supply(root, name, kind="Battery", **values):
    d = root / "class/power_supply" / name
    d.mkdir(exist_ok=True, parents=True)
    (d / "type").write_text(kind)
    (d / "uevent").write_text("".join(f"POWER_SUPPLY_{k.upper()}={v}\n" for k, v in values.items() if v is not None))
    return d


class Battery(SessionCase):
    def setUp(self):
        super().setUp()
        self.root = Path.home() / "sys"
        env = patch.dict(os.environ, LINGO_SYSFS=str(self.root), NO_COLOR="1")
        env.start()
        self.addCleanup(env.stop)

    def pack(self, name="BAT0", **values):
        info = dict(status="Discharging", energy_now=20_000_000, energy_full=40_000_000,
                    energy_full_design=50_000_000, capacity=50, power_now=10_000_000, cycle_count=12)
        return supply(self.root, name, **dict(info, **values))

    def plug(self, state):
        return supply(self.root, "AC", "Mains", online=state)

    def test_menu_command_and_real_lingo_report_use_the_same_counters(self):
        self.pack()
        self.plug(0)
        menu = self.pick(self.send("choose", id="settings"), w.HARDWARE)
        view = self.pick(menu, w.BATTERY)
        self.assertEqual(view["ability"], "battery.read")
        for label in ("50%", "2 hours", "10.0 W", "80% of new", "Checked at"):
            self.assertIn(label, view["written"])
        self.assertEqual(self.ask("What's the command for that?")["code"], "bro battery")
        report = self.owner("bro battery")
        for label in ("50% left", "2 h 00 min", "10.0 W", "health 80% of new"):
            self.assertIn(label, report)
        for text in ("bro battery", "How much battery do I have?", "How much juice is left?"):
            self.assertEqual(self.ask(text)["title"], view["title"])
        self.assertEqual(self.pick(self.ask("battery"), "health")["title"], "About 20% less than new.")

    def test_movie_answers_the_duration_then_rereads_drain_and_names_the_time(self):
        self.pack(energy_now=25_000_000, capacity=63)
        view = self.ask("Can I watch a two-hour movie without plugging in?")
        self.assertEqual(view["title"], "About 30 minutes to spare.")
        self.assertIn("2 hours 30 minutes left", view["written"])
        self.assertIn("once the movie is playing", view["written"])
        self.assertIn("Checked at", view["detail"])
        self.assertIn("\nChecked at", view["detail"])
        self.assertEqual([c["text"] for c in view["choices"]], [w.RETRY, w.BATTERY_NOW])
        self.pack(power_now=20_000_000)
        self.assertEqual(self.pick(view, w.RETRY)["title"], "About 1 hour short.")
        self.assertEqual(self.ask("Will my battery last 90 minutes?")["title"], "About 30 minutes short.")
        self.assertEqual(self.ask("Can I watch a 1.5-hour movie on battery?")["title"], "About 30 minutes short.")
        self.assertIn(w.BATTERY_CLOSE, self.ask("Will my battery last an hour?")["written"])
        self.assertIn(w.BATTERY_CLOSE, self.ask("Will my battery last 1h?")["written"])

    def test_charging_time_is_never_offered_as_movie_runtime(self):
        self.pack(status="Charging")
        self.plug(1)
        charge = self.ask("How long until full?")
        self.assertIn("2 hours to full", charge["written"])
        self.assertIn("10.0 W going in", charge["written"])
        estimate = self.ask("Can I watch a two-hour movie without plugging in?")
        self.assertIn(w.BATTERY_ON_BATTERY, estimate["written"])
        self.assertNotIn("to spare", estimate["written"])
        self.assertNotIn("hours left", estimate["written"])
        self.plug(0)
        self.assertIn(w.BATTERY_DISAGREE, self.ask("Is this charger working?")["written"])

    def test_connected_and_losing_charge_and_recheck_with_the_same_load(self):
        self.plug(1)
        self.pack()
        for text in ("Is this charger keeping up?", "My battery goes down while it's plugged in",
                     "Why isn't it charging while I play?", "The charger can't keep up"):
            view = self.ask(text)
            self.assertEqual(view["title"], w.BATTERY_FALL, text)
            self.assertIn("10.0 W going out", view["written"])
            self.assertIn(w.BATTERY_DIRECT, view["body"])
            self.assertNotIn("review", view)
        self.pack(status="Charging")
        self.assertEqual(self.pick(view, w.RETRY)["title"], w.BATTERY_GAIN)
        self.pack(status="Not charging", power_now=0)
        self.assertEqual(self.ask("Is my charger keeping up?")["title"], w.BATTERY_HELD)
        self.pack(status="Full", power_now=0)
        self.assertEqual(self.ask("Is the charger working?")["title"], w.BATTERY_FULL)

    def test_health_names_the_basis_not_age_or_life_expectancy(self):
        self.pack()
        health = self.ask("How much capacity has my battery lost?")
        for label in ("20% less", "80%", "40.0 Wh full", "50.0 Wh new", "12 cycles"):
            self.assertIn(label, health["written"])
        self.pack(energy_full=51_000_000, cycle_count=0)
        self.assertEqual(self.ask("Is my battery healthy?")["title"], w.BATTERY_ORIGINAL)
        self.pack(energy_full_design=0)
        self.assertEqual(self.ask("Is my battery worn out?")["title"], w.BATTERY_NO_HEALTH)

    def test_missing_fields_and_peripheral_batteries_do_not_claim_zero_or_offline(self):
        self.pack("MOUSE", scope="Device")
        self.pack("GONE", present=0)
        supply(self.root, "dock", "USB", online=1, scope="Device")
        self.assertEqual(self.ask("battery")["title"], w.BATTERY_MISSING)
        self.assertIsNone(stats.on_ac())
        supply(self.root, "B", status="Discharging", capacity=141, power_now="unknown")
        self.plug(None)
        self.assertEqual(self.ask("Is my charger working?")["title"], w.BATTERY_NO_AC)
        self.assertEqual(self.ask("How long will my battery last?")["title"], w.BATTERY_NO_RATE)
        self.assertIn("Charge unavailable", self.owner("bro battery"))
        supply(self.root, "B", status="Discharging", capacity=0)
        self.assertEqual(self.ask("battery")["title"], "0% left.")

    def test_weighted_two_pack_percentage_and_incomplete_or_mixed_rates(self):
        self.pack()
        self.pack("BAT1", energy_now=15_000_000, energy_full=60_000_000, capacity=25)
        view = self.ask("battery")
        self.assertEqual(view["title"], "35% left.")
        self.assertIn("1 hour 45 minutes", view["written"])
        self.assertIn("Battery 2 · 25% charged", view["written"])
        self.pack("BAT1", power_now=None)
        self.assertIn(w.BATTERY_NO_RATE, self.ask("battery")["written"])
        self.pack("BAT1", status="Charging")
        self.assertNotIn("at this pace", self.ask("battery")["written"])
        self.pack("BAT1", energy_now=None, energy_full_design=None)
        self.assertIsNone(stats.battery_reading(stats.batteries()).capacity)
        self.assertEqual(self.ask("Battery health")["title"], w.BATTERY_NO_HEALTH)

    def test_charge_and_current_units_and_usb_power(self):
        d = supply(self.root, "BAT1", charge_now=2_000_000, voltage_now=12_000_000, charge_full=4_000_000,
                   charge_full_design=5_000_000, current_now=1_000_000, status="Discharging")
        supply(self.root, "adapter", "USB_PD", online=1)
        self.assertTrue(stats.on_ac())
        self.assertEqual(stats.battery_reading(stats.batteries()), (50, 80, "Discharging", 12.0, 2.0))
        (d / "scope").write_text("Device")
        self.assertEqual(stats.batteries(), [])
        self.assertEqual(self.ask("battery")["title"], w.BATTERY_MISSING)

    def test_charge_without_voltage_reports_hours_and_capacity_but_never_watts(self):
        supply(self.root, "BAT", charge_now=2_000_000, charge_full=4_000_000, charge_full_design=5_000_000,
               current_now=1_000_000, status="Discharging")
        self.assertEqual(stats.battery_reading(stats.batteries()), (50, 80, "Discharging", None, 2.0))
        self.assertIn("4,000 mAh full", self.ask("Battery health")["written"])
        self.assertNotIn(" W ", self.ask("battery")["written"])
        self.assertIn("2 h 00 min", self.owner("bro battery"))

    def test_request_boundaries_keep_the_controller_and_the_bar_distinct(self):
        self.pack()
        for text in ("Show my controller's battery level", "How much battery does my gamepad have left?",
                     "My Bluetooth mouse is losing charge", "How much capacity has my phone battery lost?",
                     "Hide the battery", "What can the battery look like?", "How long before the screen turns off?",
                     "Make the battery last", "My game got choppy after I plugged in the charger"):
            self.assertIsNone(battery.intent(text.lower()), text)
        self.assertEqual(self.ask("How much battery does my controller have left?")["ability"], "controller.charge")
        self.assertTrue(self.ask("What can the battery look like?")["browsing"])
        self.assertEqual(self.ask("Hide the battery")["changed"], "bar.show-battery")
        self.assertNotIn("changed", self.ask("Don't show the battery"))
        self.assertNotIn("changed", self.ask("Battery health and hide the battery"))
        self.assertEqual(self.ask("Put it back")["kind"], "result")
        for topic, minutes in (("charge", True), ("health", 1455), ("calibrate", 0)):
            with self.assertRaises(ValueError):
                self.s.plan("battery.inspect", topic=topic, minutes=minutes)


if __name__ == "__main__":
    unittest.main()
