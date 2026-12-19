"""tools/testguard run python3 -IB bigbro/test/t_windows.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import session
import window_map as wm
import windows
import words as w


def window(app, addr, monitor, desk, **extras):
    data = dict(address=addr, pid=os.getpid(), mapped=True, hidden=False, floating=False,
                workspace=dict(id=desk, name=str(desk)), at=[52, 100], size=[600, 400], monitor=monitor,
                title="Private document • file:///do-not-display", initialTitle="Secret", **{"class": app})
    return {**data, **extras}


class Visits(SessionCase):
    """Model only the compositor socket. The parser, decisions and process birth check are real."""

    def setUp(self):
        super().setUp()
        self.here = dict(id=0, name="eDP-1", x=0, y=0, width=1920, height=1080, scale=1.5,
                         focused=True, activeWorkspace=dict(id=1, name="1"))
        self.other = dict(id=3, name="DP-2", x=1280, y=0, width=1920, height=1080, scale=1,
                          focused=False, activeWorkspace=dict(id=4, name="4"))
        self.panels = [self.here, self.other]
        self.browser = window("firefox", "0x9ffa", 0, 2, focusHistoryID=1)
        self.chat = window("discord", "0x55ab", 0, 1, focusHistoryID=0)
        self.clients = [self.browser, self.chat]
        self.active = self.chat
        self.sent = []
        self.lying = False
        self.sig = "test_display"
        for change in (patch.object(wm.state, "hypr_sig", lambda: self.sig),
                       patch.object(wm.desktop, "compositor", self.compositor)):
            change.start()
            self.addCleanup(change.stop)

    def compositor(self, op, value, *, instance):
        self.assertEqual(instance, self.sig)
        if op == "-j":
            return json.dumps({"monitors": self.panels, "clients": self.clients, "activewindow": self.active}[value])
        self.assertEqual(op, "dispatch")
        self.sent.append(value)
        address = re.search(r'window = "address:(0x[0-9a-f]+)"', value)[1]
        item = next(c for c in self.clients if c["address"] == address)
        if self.lying:
            return "ok"
        if value.startswith("hl.dsp.focus("):
            self.active = item
            item.update(hidden=False, minimized=False)
            for panel in self.panels:
                panel.update(focused=panel["id"] == item["monitor"])
                if panel["focused"]:
                    panel.update(activeWorkspace=item["workspace"])
        elif "window.move" in value:
            if "workspace" in value:
                self.assertIn('workspace = "1", follow = false', value)
                item.update(workspace=self.here["activeWorkspace"], monitor=0, hidden=False)
            else:
                x, y = re.search(r"x = (-?\d+), y = (-?\d+)", value).groups()
                item.update(at=[int(x), int(y)])
        else:
            self.assertIn('window.alter_zorder', value)
        return "ok\n"

    def test_ask_then_go_to_the_browser_without_rearranging_anything(self):
        result = self.ask("Where did my browser window go?")
        self.assertIn("Firefox", result["title"])
        self.assertIn("workspace 2", result["written"])
        self.assertEqual(result["command"], w.WINDOW_BROWSER_COMMAND)
        self.assertEqual(result["ability"], "windows.find")
        self.assertFalse(self.sent)
        self.assertTrue(self.pick(result, "Go to Firefox")["handoff"])
        self.assertEqual(self.sent, ['hl.dsp.focus({window = "address:0x9ffa"})'])
        self.assertEqual(self.here["activeWorkspace"]["id"], 2)
        self.pick(result, "Go to Firefox")
        self.assertEqual(len(self.sent), 1)

    def test_minimized_or_hidden_and_other_display(self):
        self.browser.update(hidden=True, minimized=True, monitor=3, at=[1600, 70])
        view = self.ask("I can't find my Firefox window")
        self.assertIn("minimized", view["title"])
        self.assertFalse(self.sent)
        self.assertTrue(self.pick(view, "Restore")["handoff"])
        self.assertEqual(self.active, self.browser)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.ask("Switch to Discord")["handoff"])
        view = self.ask("Where did Firefox go?")
        self.assertIn("screen 2", view["written"])
        self.assertTrue(self.pick(view, "Go to Firefox")["handoff"])
        self.assertFalse(any("move" in s for s in self.sent))

    def test_lost_display_recovery_is_for_one_window(self):
        self.panels.pop()
        self.browser.update(monitor=3, at=[2300, -100], floating=True)
        view = self.ask("Where is my browser window?")
        self.assertIn("off the screen", view["written"])
        self.assertIn(w.WINDOW_MOVE, view["written"])
        self.assertFalse(self.sent)
        result = self.pick(view, "Bring Firefox here")
        self.assertTrue(result["handoff"])
        self.assertEqual(self.browser["at"], [340, 160])
        self.assertEqual(self.browser["monitor"], 0)
        self.assertEqual(self.browser["workspace"]["id"], 1)
        self.assertTrue(all('address:0x9ffa' in command for command in self.sent))
        self.assertFalse(any("close" in command or "exec" in command for command in self.sent))

    def test_stale_screen_number_but_already_migrated_workspace(self):
        self.browser.update(at=[-3000, 400], floating=True, workspace=dict(id=1, name="1"))
        self.assertIn("Bring Firefox here", self.ask("Take me to Firefox")["written"])
        self.ask("What windows are open?")
        result = self.ask("Bring Firefox here")
        self.assertEqual(result["ability"], "windows.recover")
        self.assertIn("review", result)
        self.assertFalse(self.sent)
        self.assertTrue(self.approve(result)["handoff"])
        self.assertFalse(any("workspace" in c for c in self.sent))
        self.assertIn("x = 340", self.sent[0])

    def test_special_workspace_only_takes_the_selected_window(self):
        self.browser.update(workspace=dict(id=-99, name="special:parked"), hidden=True)
        self.chat.update(workspace=self.browser["workspace"])
        result = self.ask("I lost my browser window")
        self.assertIn("tucked away", result["title"])
        self.assertTrue(self.pick(result, "Bring")["handoff"])
        self.assertEqual(self.chat["workspace"]["name"], "special:parked")
        self.assertNotIn("parked", str(self.sent))

    def test_group_members_and_swallowed_parents(self):
        self.browser.update(grouped=["0x9ffa", "0x55ab"], monitor=92)
        self.ask("Focus Firefox")
        self.assertFalse(self.sent)
        self.chat.update(swallowing=self.browser["address"])
        self.assertEqual(self.ask("Where did Firefox go?")["title"], w.WINDOW_NONE)
        self.assertFalse(self.sent)

    def test_picking_an_app_name_from_the_list_shows_the_rescue_before_moving(self):
        self.browser.update(monitor=12)
        review = self.pick(self.ask("Find my windows"), "Firefox")
        self.assertIn(w.WINDOW_MOVE, review["body"])
        self.assertIn("review", review)
        self.assertFalse(self.sent)
        self.assertTrue(self.approve(review)["handoff"])
        self.assertTrue(self.sent)

    def test_switching_and_relocating_are_not_interchangeable(self):
        view = self.ask("Bring Firefox here")
        self.assertIn("Go to Firefox", view["written"])
        self.assertNotIn("handoff", view)
        self.assertFalse(self.sent)

    def test_named_workspace_game_and_negated_question(self):
        self.browser.update(workspace=dict(id=-1300, name="gaming"))
        view = self.ask("My game disappeared when I clicked away")
        self.assertIn("gaming workspace", view["title"])
        self.assertIn("Firefox", self.ask("I can’t switch to Firefox")["written"])
        self.assertFalse(self.sent)
        self.assertTrue(self.pick(self.ask("I lost my game"), "Go to Firefox")["handoff"])

    def test_more_than_one_and_keyboard_free_path_never_return_a_window_title(self):
        second = window("firefox", "0x9ffb", 0, 2)
        self.clients.append(second)
        view = self.ask("Go to Firefox")
        self.assertFalse(self.sent)
        self.assertEqual(len(view["choices"]), 2)
        self.assertEqual(len({c["text"] for c in view["choices"]}), 2)
        self.assertNotIn("Secret", str(view))
        self.assertNotIn("file://", str(view))
        self.assertNotIn("Private", str(self.s.actions["windows"].options))
        self.assertTrue(self.ask("second")["handoff"])
        self.assertEqual(self.active, second)
        view = self.pick(self.ask("Settings"), "Find a window")
        self.assertEqual(len(view["choices"]), 3)
        self.assertIn("Discord", view["choices"][0]["text"])

    def test_stale_address_process_workspace_compositor_and_screen_changes(self):
        for field, changed in [("pid", 2000000000), ("address", "0x44"), ("class", "chromium"),
                               ("at", [75, 18]), ("workspace", dict(id=8, name="8")), ("mapped", False)]:
            view = self.ask("I lost my browser window")
            before, self.browser[field] = self.browser[field], changed
            self.assertEqual(self.pick(view, "Go to")["phase"], "failed")
            self.browser[field] = before
        view = self.ask("Find my browser")
        with patch.object(wm, "birth", return_value=1):
            self.assertEqual(self.pick(view, "Go to")["phase"], "failed")
        view = self.ask("Find my browser")
        self.sig = "second_login"
        self.assertEqual(self.pick(view, "Go to")["phase"], "failed")
        view = self.ask("Find my browser")
        self.panels.pop()
        self.assertEqual(self.pick(view, "Go to")["phase"], "failed")
        self.assertFalse(self.sent)

    def test_acknowledgment_without_focus_is_not_success(self):
        self.lying = True
        view = self.ask("Go to Firefox")
        self.assertEqual(view["title"], w.SETTING_FAILED)
        self.assertNotIn("handoff", view)
        self.assertEqual(len(self.sent), 1)
        self.browser.update(monitor=7)
        self.assertEqual(self.pick(self.ask("Where is Firefox?"), "Bring")["phase"], "failed")
        self.assertEqual(len(self.sent), 2)

    def test_near_misses_never_handoff(self):
        for text in ("Don't go to Firefox", "Where's Firefox?", "Focus Firefox and mute the mic",
                     "Where did my window go", "I can't switch to Firefox", "Don't restore it",
                     "Why can't I find firefox", "Focus Firefox after ten minutes", "Open a different window",
                     "Find Firefox | reboot", "What if I focus Firefox", "what's the command for find my windows"):
            self.ask(text)
            self.assertFalse(self.sent, text)
        for text in ("switch to dark mode", "restore the screen brightness", "where is my screenshot",
                     "find the battery settings", "the second monitor is black", "close this window"):
            self.assertIsNone(windows.intent(text), text)

    def test_untrusted_lookups_and_responses(self):
        self.browser.update(address='0x44"}) hl.exec_cmd("never")')
        self.assertEqual(self.ask("Go to Firefox")["title"], w.WINDOW_NONE)
        self.assertFalse(self.sent)
        self.here.update(activeWorkspace=dict(id=-1310, name='evil" }'))
        self.assertEqual(self.ask("Where is my window?")["title"], w.WINDOW_MISSING)
        with patch.object(wm.desktop, "compositor", return_value="unknown"):
            self.assertEqual(self.ask("Where is my window?")["title"], w.WINDOW_MISSING)
        self.assertFalse(self.sent)

    def test_unavailable_and_empty_desktops(self):
        self.clients.clear()
        self.assertEqual(self.ask("Where did my window go?")["title"], w.WINDOW_EMPTY)
        self.sig = None
        self.assertIn("Super+Tab", self.ask("Find my windows")["written"])
        self.assertFalse(self.sent)


if __name__ == "__main__":
    unittest.main()
