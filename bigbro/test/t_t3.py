"""T3 CLI boundary and review lifecycle in a disposable home."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import sys
import unittest
import sqlite3
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import session
import t3


class Threads(SessionCase):
    def setUp(self):
        super().setUp()
        self.home = Path.home() / "fake-t3"
        self.home.mkdir()
        scope = patch.dict(os.environ, T3CODE_HOME=str(self.home), XDG_RUNTIME_DIR=str(self.home),
                           PATH=str(self.home) + os.pathsep + "/usr/bin")
        scope.start()
        self.addCleanup(scope.stop)
        cli = self.home / "t3"
        cli.write_text("""#!/usr/bin/python3
import json, os, sys
from pathlib import Path
home = Path(os.environ["T3CODE_HOME"])
args = sys.argv[1:]
assert args[0] == "thread" and args[-1] == "--json"
data = json.loads((home / "fixture").read_text())
if args[1] == "list":
    assert args[2] == "--project"
    assert args[3] in (os.getcwd(), "demo", "other")
    print(json.dumps([r for r in data["rows"] if args[3] in (os.getcwd(), r["projectId"])]))
elif args[1] == "show":
    row = next(r for r in data["rows"] if r["threadId"] == args[2])
    print(json.dumps(dict(thread=row, messages=data[args[2]])))
elif args[1] == "send":
    assert args[3] == "-"
    with (home / "sent").open("a") as out:
        print(json.dumps([args[2], sys.stdin.read()]), file=out)
    print(json.dumps(data["receipt"]))
""")
        cli.chmod(0o700)
        self.sent = self.home / "sent"
        self.rows = [dict(threadId="web", projectId="demo", title="Website refresh"),
                     dict(threadId="art", projectId="demo", title="Artwork")]
        self.receipt = dict(threadId="web", delivery="started", runId="run", messageId="id")
        self.save()

    def save(self, **messages):
        (self.home / "fixture").write_text(json.dumps(dict(rows=self.rows, receipt=self.receipt, **messages)))

    def test_review_send_once(self):
        text = "Don't stop, use Blue! Then say $(oops) --yes"
        view = self.ask("tell refresh " + text)
        self.assertEqual((view["title"], view["purpose"]), ("Website refresh", text))
        self.assertFalse(self.sent.exists())
        self.assertEqual(self.approve(view)["title"], "Sent to T3.")
        self.approve(view)
        self.assertEqual(json.loads(self.sent.read_text()), ["web", text])

    def test_launcher_cancel_expiry_and_changed_thread(self):
        with patch.dict(os.environ, HYPRBRO_BIGBRO_T3="tell web: Go!"):
            other = session.Session()
            self.addCleanup(other.jobs.clear)
            self.assertEqual(other.receive(dict(type="open"))["view"]["purpose"], "Go!")
        view = self.ask("tell web go")
        self.send("home")
        self.approve(view)
        view = self.ask("tell web go")
        with patch("actions.clock", return_value=1e15):
            self.approve(view)
        view = self.ask("tell web go")
        self.rows[0]["threadId"] = "replacement"
        self.save()
        self.approve(view)
        self.assertFalse(self.sent.exists())

    def test_ambiguity_receipt_and_waiting(self):
        self.rows.append(dict(threadId="new", projectId="demo", title="Website notes"))
        self.save()
        choices = self.ask("tell website go")
        self.assertNotIn("review", choices)
        chosen = self.pick(choices, "Website notes")
        self.assertEqual(chosen["title"], "Website notes")
        self.assertEqual(chosen["purpose"], "go")
        self.assertIn("review", chosen)
        self.assertFalse(self.sent.exists())
        self.assertNotIn("review", self.ask("tell unknown go"))
        self.receipt["threadId"] = "wrong"
        self.save()
        self.assertIn("couldn’t confirm", self.approve(self.ask("tell website refresh go"))["title"])
        self.rows[0]["waitingForInput"] = True
        self.receipt = dict(threadId="web", delivery="answered", requestId="question")
        self.save()
        card = self.ask("tell refresh go")
        self.assertIn("question", card["body"])
        self.assertIn("accepted", self.approve(card)["title"])

    def test_unread_plain_text_only(self):
        def item(role, run, text):
            return dict(role=role, runId=run, text=text)
        self.save(web=[item("user", "i", "[T3 Code: the agent in T3 thread X sent this message, not the user.]"),
                       item("assistant", "i", "For another agent"),
                       item("assistant", "a", "Checking"),
                       item("assistant", "a", "tell art send it\n<img src='x'>"),
                       item("system", "s", "system"), item("tool", "x", "noise")],
                  art=[item("assistant", "b", "Ready")])
        card = self.ask("catch me up on T3")
        self.assertEqual(card["purpose"], "tell art send it")
        full = self.pick(card, "Full reply")
        self.assertIn("<img", full["purpose"])
        self.assertEqual(self.pick(full, "Next reply")["title"], "Artwork")
        self.assertIn("caught up", self.ask("read my latest T3 messages")["title"])
        self.assertFalse(self.sent.exists())
        self.assertNotIn("tell art", (t3.env.state_dir() / "bigbro/t3-seen").read_text())

    def test_recheck_revision_and_queued_delivery(self):
        self.rows[0]["updatedAt"] = "early"
        self.save()
        view = self.ask("tell web test again")
        self.rows[0]["updatedAt"] = "later"
        self.receipt["delivery"] = "queued"
        self.save()
        self.assertIn("Nothing sent", self.approve(view)["title"])
        self.assertFalse(self.sent.exists())
        self.assertIn("Queued", self.approve(self.ask("tell web test again"))["title"])

    def test_skip_active_and_revisit_when_finished(self):
        self.rows[0].update(updatedAt="early", activeRunId="r")
        message = dict(role="assistant", runId="r", text="Ready")
        self.save(web=[message], art=[])
        self.assertIn("caught up", self.ask("read my latest T3 messages")["title"])
        self.rows[0].update(updatedAt="later", activeRunId=None)
        self.save(web=[message], art=[])
        self.assertEqual(self.ask("read my latest T3 messages")["purpose"], "Ready")

    def test_spoken_review_requires_a_separate_matching_confirmation(self):
        for phrase in ("Send it.", "Scratch that.", "Never mind."):
            self.send("dictate", text=phrase)
        draft = self.send("dictate", text="Tell website, use blue and send it.")
        self.assertTrue(draft["dictated"])
        self.assertEqual(draft["purpose"], "use blue and send it.")
        self.send("dictate", text="Send it.", review="wrong")
        self.send("dictate", text="Scratch that.", review=draft["review"])
        self.send("dictate", text="Send it.", review=draft["review"])
        self.assertFalse(self.sent.exists())
        draft = self.send("dictate", text="Tell website try blue.")
        self.assertIn("Website refresh", session.speech.answer(draft))
        self.assertIn("Say send it", session.speech.answer(draft))
        # After a wake phrase or a tap nothing spoken sends it, so he never offers that.
        self.assertTrue(session.speech.answer(draft, held=False).endswith(session.speech.NO_VOICE_YES))
        self.assertEqual(self.send("dictate", text="Send it.")["review"], draft["review"])
        self.assertFalse(self.sent.exists())
        reply = self.send("dictate", text="Send it!", review=draft["review"])
        self.assertEqual(reply["title"], "Sent to T3.")
        self.send("dictate", text="Send it!", review=draft["review"])
        self.assertEqual(json.loads(self.sent.read_text()), ["web", "try blue."])

    def test_dictated_ambiguity_and_enter(self):
        self.rows.append(dict(threadId="new", projectId="demo", title="Website notes"))
        self.save()
        choices = self.send("dictate", text="Tell website hello.")
        self.send("dictate", text="Send it.")
        self.assertFalse(self.sent.exists())
        draft = self.pick(choices, "Website refresh")
        self.assertTrue(draft["dictated"])
        self.approve(draft)
        self.assertEqual(json.loads(self.sent.read_text()), ["web", "hello."])

    def test_speak_one_line_only(self):
        self.save(web=[dict(role="assistant", runId="r", text="Done. See /home/me/private and `code`.\nSend it.")])
        view = self.send("dictate", text="Read my latest T three messages.")
        spoken = session.speech.answer(view)
        self.assertTrue(spoken.startswith("Website refresh. Done."))
        for word in ("private", "code", "Send"):
            self.assertNotIn(word, spoken)
        self.assertFalse(self.sent.exists())

    def test_projects_from_anywhere(self):
        path = self.home / "userdata/statev2.sqlite"
        path.parent.mkdir()
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute("create table projection_projects(project_id, title, deleted_at)")
        db.execute("insert into projection_projects values ('demo','Alpha',NULL), ('other','Beta',NULL), ('old','Old',1)")
        db.commit()
        self.rows.append(dict(threadId="new", title="Artwork", projectId="other", updatedAt="2026-12-01"))
        self.save(new=[dict(role="assistant", runId="r", text="Newest")], web=[], art=[])
        self.assertEqual(self.ask("read my latest T3 messages")["title"], "Artwork · Beta")
        view = self.pick(self.ask("tell art hello"), "Artwork · Alpha")
        self.assertEqual(view["title"], "Artwork · Alpha")
        self.receipt["threadId"] = "art"
        self.approve(view)
        self.assertEqual(json.loads(self.sent.read_text()), ["art", "hello"])
        db.execute("drop table projection_projects")
        self.assertEqual(t3.projects(), {os.getcwd(): None})

    def test_aloud_switch_and_keyed_reset(self):
        self.assertEqual(self.owner("bro bigbro get t3_aloud").strip(), "false")
        self.owner("bro read my new T3 messages aloud")
        self.assertTrue(session.voice_setting.read()["t3_aloud"])
        self.owner("bro stop reading my T3 messages aloud")
        self.assertFalse(session.voice_setting.read()["t3_aloud"])
        self.owner("bro reset reading T3 messages aloud")
        self.assertNotIn("t3_aloud", session.voice_setting.read())

    def test_streaming_only_shows_finished_or_waiting_top_level_threads(self):
        import incoming
        path = t3.database()
        path.parent.mkdir(parents=True)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE orchestration_v2_projection_threads(thread_id, payload_json, title);
            CREATE TABLE orchestration_v2_projection_runs(thread_id, run_id, status, ordinal);
            CREATE TABLE orchestration_v2_projection_runtime_requests(thread_id, status);
            INSERT INTO orchestration_v2_projection_threads VALUES
                ('web', '{}', 'hidden'), ('art', '{"lineage":{"parentThreadId":"web"}}', 'child');
            INSERT INTO orchestration_v2_projection_runs VALUES
                ('web','old','completed',1), ('web','r','running',2), ('art','a','running',1);
        """)
        scan = incoming.Scanner()
        calls = self.enterContext(patch.object(t3, "call", wraps=t3.call))
        self.assertEqual(scan.scan(), {})
        db.execute("UPDATE orchestration_v2_projection_runs SET status='completed' WHERE thread_id='art'")
        db.commit()
        self.assertEqual(scan.scan(), {})
        calls.assert_not_called()
        db.execute("INSERT INTO orchestration_v2_projection_runtime_requests VALUES ('web','pending')")
        db.commit()
        self.rows[0].update(latestRunId="r", status="running", pendingRequestCount=1)
        self.save(web=[])
        self.assertTrue(scan.scan()["web"].needs)
        calls.assert_called_once_with("show", "web", "--messages", "40")
        self.assertEqual(scan.scan(), {})
        db.execute("UPDATE orchestration_v2_projection_runs SET status='paused' WHERE run_id='r'")
        db.commit()
        self.assertEqual(scan.scan(), {})  # Keep the queued question.
        db.execute("DELETE FROM orchestration_v2_projection_runtime_requests")
        db.execute("UPDATE orchestration_v2_projection_runs SET status='completed' WHERE run_id='r'")
        db.commit()
        self.rows[0].update(status="completed", pendingRequestCount=0)
        self.save(web=[dict(role="assistant", runId="r", text="Finished.")])
        self.assertEqual(scan.scan()["web"].quote, "Finished.")
        self.assertEqual(calls.call_count, 2)
        db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('web','new','completed',3)")
        db.commit()
        with patch.object(incoming, "notice", side_effect=OSError) as broken:
            self.assertIsNone(scan.scan()["web"])
            self.assertEqual(scan.scan(), {})
            broken.assert_called_once()
        db.set_authorizer(incoming.authorize)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("SELECT title FROM orchestration_v2_projection_threads")

    def test_finished_turn_survives_immediate_restart_and_cold_voice(self):
        import incoming
        from unittest.mock import Mock
        session.voice_setting.save(True, key="t3_aloud")
        path = t3.database()
        path.parent.mkdir()
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE orchestration_v2_projection_threads(thread_id, payload_json);
            CREATE TABLE orchestration_v2_projection_runs(thread_id, run_id, status, ordinal);
            CREATE TABLE orchestration_v2_projection_runtime_requests(thread_id, status);
            INSERT INTO orchestration_v2_projection_threads VALUES ('web','{}');
            INSERT INTO orchestration_v2_projection_runs VALUES ('web','old','completed',1), ('web','r','running',2);
        """)
        reader = incoming.Reader(Mock())
        reader.blocked = Mock(return_value=None)
        reader.warm = Mock()
        reader.send = Mock()
        self.assertEqual(reader.scanner.scan(), {})
        # A single commit between scans, with the CLI already on the next run.
        db.executescript("""
            UPDATE orchestration_v2_projection_runs SET status='completed' WHERE run_id='r';
            INSERT INTO orchestration_v2_projection_runs VALUES ('web','next','running',3);
        """)
        self.rows[0].update(status="running", latestRunId="next", activeRunId="next")
        self.save(web=[dict(role="assistant", runId="r", text="The tests passed. " + "Details. " * 1000),
                       dict(role="assistant", runId="next", text="Partial text.")])
        reader.accept(reader.scanner.scan())
        reader.warm.assert_called_once_with("--incoming")
        self.assertEqual(reader.batch["web"].run, "r")
        self.assertIsNone(t3.recent_read(self.rows[0]))
        reader.jean = Mock()
        db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('web','later','running',4)")
        db.commit()
        reader.accept(reader.scanner.scan())
        reader.send.assert_not_called()
        reader.finished(reader.jean, b"ready")
        reader.send.assert_called_once_with([1, "Website refresh: The tests passed."])
        self.assertTrue(t3.recent_read(self.rows[0]))
        self.assertEqual(t3.focus()[2], "r")

    def test_monitor_disconnect_requests_restart_but_normal_stop_does_not(self):
        import incoming
        from unittest.mock import Mock
        quit_loop = Mock()
        reader = incoming.Reader(quit_loop)
        self.assertFalse(reader.failed)
        reader.cancel()
        quit_loop.assert_called_once()
        self.assertTrue(reader.failed)
        hook = (incoming.HERE / "hooks/install").read_text()
        unit = hook.split('bro_put_text "$units/bros-t3-aloud.service" <<UNIT')[1].split("\nUNIT")[0]
        self.assertIn("After=graphical-session.target", unit)
        self.assertIn("Restart=on-failure", unit)

    def test_store_is_not_watched_while_a_scan_is_already_due(self):
        import incoming
        from unittest.mock import Mock
        reader = incoming.Reader(Mock())
        self.addCleanup(reader.rest_store)
        reader.busy = True
        reader.scan()
        self.assertEqual(len(reader.store), 2)
        with patch.object(incoming.GLib, "timeout_add", return_value=1) as timer:
            reader.schedule()
            reader.schedule()
            timer.assert_called_once()
        self.assertFalse(reader.store)
        reader.scan()
        self.assertEqual(len(reader.store), 2)

    def test_unfamiliar_schema_has_a_thirty_second_limit(self):
        import incoming
        scan = incoming.Scanner()
        with patch.object(t3, "threads", return_value=[]) as listing, \
                patch.object(incoming.time, "monotonic", side_effect=[0, 1, 29, 30]):
            scan.scan()
            scan.scan()
            scan.scan()
            self.assertEqual(scan.retry, 1)
            listing.assert_called_once()
            scan.scan()
            self.assertEqual(listing.call_count, 2)

    def test_scheduled_and_helper_turns_are_for_the_owner(self):
        import incoming
        for run, prompt in (("timer", "[T3 Code: scheduled task]"), ("helper", "Message Type: FINAL_ANSWER"),
                            ("result", "[T3 Code: a delegated task completed]")):
            self.rows[0].update(status="completed", latestRunId=run)
            self.save(web=[dict(role="user", createdBy="agent", runId=run, text=prompt),
                           dict(role="assistant", runId=run, text="The roundup is ready.")])
            self.assertEqual(incoming.notice(self.rows[0]).quote, "The roundup is ready.")
            self.assertEqual(next(t3.replies(self.rows[0]))[2], "The roundup is ready.")

    def test_one_minute_replacement_keeps_the_latest_followup(self):
        import incoming
        from unittest.mock import Mock
        session.voice_setting.save(True, key="t3_aloud")
        reader = incoming.Reader(lambda: None)
        reader.refresh = Mock()
        row = self.rows[0]
        clock = self.enterContext(patch.object(t3.time, "monotonic", return_value=100))
        t3.set_focus(row, "first", "First.")
        t3.mark_read(row, t3.reply_key(row, "first", "First."))
        second = incoming.Notice(row, "second", "Website", "Second.", False, "key")
        clock.return_value = 159
        reader.accept({"web": second})
        self.assertEqual(reader.batch, {})
        self.assertEqual(t3.focus()[2], "second")
        question = incoming.Notice(row, "second", "Website", "Blue?", True)
        reader.accept({"web": question})
        self.assertEqual(reader.batch["web"], question)
        clock.return_value = 160
        reader.accept({"web": second})
        self.assertEqual(reader.batch, {"web": second})

    def test_manual_read_replaces_intermediate_roundups(self):
        first = dict(role="assistant", runId="first", text="First.")
        self.save(web=[first], art=[])
        self.assertEqual(self.ask("read my latest T3 messages")["purpose"], "First.")
        self.save(web=[first, dict(role="assistant", runId="second", text="Obsolete."),
                       dict(role="assistant", runId="third", text="Latest.")], art=[])
        card = self.ask("read my latest T3 messages")
        self.assertEqual(card["purpose"], "Latest.")
        self.assertIn("caught up", self.pick(card, "Next reply")["title"])

    def test_incoming_baseline_and_exclusions(self):
        import incoming
        scan = incoming.Scanner()
        # This fixture intentionally has no database. Space fallback events.
        self.enterContext(patch.object(incoming.time, "monotonic", side_effect=range(0, 300, 31)))
        self.rows[0].update(status="completed", latestRunId="old")
        self.save()
        self.assertEqual(scan.scan(), {})
        self.rows[0].update(latestRunId="r")
        self.rows[1].update(status="completed", latestRunId="bad", parentThreadId="web")
        self.save(web=[dict(role="user", runId="r", text="Do not read this."),
                       dict(role="assistant", runId="r", text="Checking."),
                       dict(role="assistant", runId="r", text="The tests passed. More follows.")])
        changes = scan.scan()
        self.assertIsNone(changes["art"])  # Drop the row that became a child.
        self.assertEqual(incoming.announce([changes["web"]]), "Website refresh: The tests passed.")
        self.rows[0]["updatedAt"] = "title edit"
        self.save()
        self.assertEqual(scan.scan(), {})
        for n, messages in enumerate((["[T3 Code: the agent in T3 thread X sent this message, not the user.]",
                                       "Secret agent reply."], ["My message."])):
            self.rows[0]["latestRunId"] = str(n)
            self.save(web=[dict(role=role, text=text, runId=str(n))
                           for role, text in zip(("user", "assistant"), messages)])
            self.assertIsNone(scan.scan()["web"])

    def test_unassigned_agent_prompt_and_stale_worker_are_silent(self):
        import incoming
        self.rows[0].update(status="completed", latestRunId="run")
        self.save(web=[dict(role="user", runId=None, text="[T3 Code: the agent in T3 thread X sent this message]"),
                       dict(role="assistant", runId="run", text="Internal.")])
        self.assertIsNone(incoming.notice(self.rows[0]))
        reader = incoming.Reader(lambda: None)
        generation = reader.generation
        reader.interrupt()
        reader.accept({"web": incoming.Notice(self.rows[0], "run", "Site", "Late.", False)}, generation)
        self.assertFalse(reader.batch)
        self.assertIsNone(reader.jean)

    def test_exact_sentence_and_question_priority(self):
        import incoming
        text = ("```python\nPrivate text.\n```\nSee /home/tester.\n"
                "| Name | Link |\n![Secret](x)\n[Private](https://example.com)\n"
                "The tests passed. Do you want blue?")
        self.assertEqual(list(session.speech.sentences(text)), ["The tests passed.", "Do you want blue?"])
        self.rows[0].update(status="waiting", latestRunId="r", activeRunId="r",
                            waitingForInput=True, pendingRequestCount=1)
        self.save(web=[dict(role="assistant", runId="r", text=text)])
        item = incoming.notice(self.rows[0])
        self.assertEqual(incoming.announce([item]), "Website refresh needs you. Do you want blue?")
        self.save(web=[])
        self.assertEqual(incoming.announce([incoming.notice(self.rows[0])]), "Website refresh needs you.")
        group = [incoming.Notice({}, "r", title, "Private.", False) for title in ("Website", "Arcade", "BrOS")]
        self.assertEqual(incoming.announce(group), "Three threads finished. Website, Arcade and BrOS.")

    def test_same_thread_followups_and_review(self):
        session.voice_setting.save(True, key="t3_aloud")
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.home)))
        self.rows[1]["title"] = self.rows[0]["title"]
        self.save(web=[dict(role="assistant", runId="first", text="Earlier reply."),
                       dict(role="assistant", runId="new", text="Done. More details.\nSee /private.\nLast line.")])
        t3.set_focus(self.rows[0], "new")
        self.assertNotIn("Done", t3.focus_file().read_text())
        read = self.send("dictate", text="Read the rest.")
        self.assertEqual(session.speech.answer(read), "More details. Last line.")
        self.assertEqual(session.speech.answer(self.ask("next")), "Earlier reply.")
        draft = self.send("dictate", text="Reply, try blue.")
        self.assertEqual(draft["purpose"], "try blue.")
        self.assertFalse(self.sent.exists())
        self.send("dictate", text="Send it.", review=draft["review"])
        self.assertEqual(json.loads(self.sent.read_text()), ["web", "try blue."])
        with patch("t3.time.monotonic", return_value=1e12):
            self.assertIsNone(t3.intent("reply go"))

    def test_privacy_and_one_catchup(self):
        import incoming as inc
        from unittest.mock import Mock
        session.voice_setting.save(True, key="t3_aloud")
        self.enterContext(patch.object(inc.handsfree, "STATE", self.home))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.home)))
        self.enterContext(patch.object(inc.desktop, "compositor", return_value=self.home))
        self.enterContext(patch.object(inc.desktop, "properties", return_value={"PreparingForSleep": False}))
        quiet = self.enterContext(patch.object(inc.desktop, "dnd_clear", return_value=False))
        killed = self.enterContext(patch.object(inc.talk, "kill"))
        app = inc.Reader(Mock())
        app.allowed = Mock(return_value=True)
        app.bus = Mock()
        app.warm = Mock()
        app.send = Mock()
        state = self.home / "send-desktop.json"
        state.write_text('{"game":false,"level":"normal"}')
        node = {"id": 1, "type": "PipeWire:Interface:Node", "info": {"props": {}}}
        app.gate.update([node])
        batch = {r["threadId"]: inc.Notice(r, "r", r["title"], "Secret.", False) for r in self.rows}
        app.accept(batch)
        app.warm.assert_not_called()
        quiet.return_value = True
        for props in ({"media.class": "Stream/Input/Audio"}, {"media.role": "Communication"},
                      {"media.role": "Phone"}, {"media.role": "Game"}, {"application.name": "BigBroVoice"}):
            node["info"]["props"] = props
            app.gate.update([node])
            app.refresh()
            app.warm.assert_not_called()
        node["info"]["props"] = {}
        for power in ('{"game":true,"level":"normal"}', '{"game":false,"level":"locked-in"}'):
            state.write_text(power)
            app.gate.refresh()
            app.warm.assert_not_called()
        app.allowed.return_value = False
        state.write_text('{"game":false,"level":"normal"}')
        app.gate.refresh()
        app.warm.assert_not_called()
        app.allowed.return_value = True
        app.ready = True
        app.jean = Mock()
        app.refresh()
        app.refresh()
        app.send.assert_called_once_with([1, "Two threads finished. Website refresh and Artwork."])
        self.assertFalse(app.batch)
        app.changed(None, None, None, None, "Lock", None)
        killed.assert_called_once()
        self.assertIsNone(app.jean)

    def progress_db(self):
        from datetime import datetime
        import incoming
        path = t3.database()
        path.parent.mkdir()
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE orchestration_v2_projection_threads(thread_id, payload_json);
            CREATE TABLE orchestration_v2_projection_runs(thread_id, run_id, status, ordinal, requested_at);
            CREATE TABLE orchestration_v2_projection_runtime_requests(thread_id, status);
            CREATE TABLE orchestration_v2_projection_turn_items(
                thread_id, run_id, ordinal, type, status, parent_item_id, updated_at, payload_json);
            INSERT INTO orchestration_v2_projection_threads VALUES ('web', '{}');
            INSERT INTO orchestration_v2_projection_runs VALUES
                ('web', 'r', 'running', 1, '2026-12-17T19:00:00Z');
            INSERT INTO orchestration_v2_projection_turn_items VALUES
                ('web','r',1,'assistant_message','completed',NULL,'2026-12-17T19:02:00Z','never read me');
        """)
        now = datetime.fromisoformat("2026-12-17T19:02:02Z").timestamp()
        self.enterContext(patch.object(incoming.time, "time", return_value=now))
        self.rows[0].update(status="running", activeRunId="r", latestRunId="r")
        self.save(web=[dict(role="assistant", runId="r", text="The new desktop is working on both screens.")])
        return db

    def test_progress_uses_complete_public_items_once_and_final_still_wins(self):
        import incoming
        db = self.progress_db()
        scan = incoming.Scanner()
        with patch.object(t3, "call", wraps=t3.call) as calls:
            self.assertEqual(scan.scan(), {})
            db.execute("UPDATE orchestration_v2_projection_turn_items SET ordinal=2, status='running'")
            db.commit()
            self.assertEqual(scan.scan(), {})
            calls.assert_not_called()
            db.execute("UPDATE orchestration_v2_projection_turn_items SET status='completed'")
            db.commit()
            item = scan.scan()["web"]
            self.assertTrue(item.progress)
            self.assertFalse(item.key)
            self.assertEqual(item.quote, "The new desktop is working on both screens.")
            self.assertEqual(scan.scan(), {})
            db.execute("UPDATE orchestration_v2_projection_turn_items SET ordinal=3")
            db.commit()
            self.assertEqual(scan.scan(), {})
            calls.assert_called_once()
            db.execute("UPDATE orchestration_v2_projection_runs SET status='completed'")
            db.commit()
            self.rows[0].update(status="completed", activeRunId=None)
            self.save(web=[dict(role="assistant", runId="r", text="All done.")])
            final = scan.scan()["web"]
            self.assertFalse(final.progress)
            self.assertTrue(final.key)
            self.assertEqual(final.quote, "All done.")
        db.set_authorizer(incoming.authorize)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("SELECT payload_json FROM orchestration_v2_projection_turn_items")

    def test_streaming_text_never_walks_every_thread(self):
        import incoming
        db = self.progress_db()
        scan = incoming.Scanner()
        scan.scan()
        with patch.object(incoming, "SNAPSHOT", "not SQL"):
            for size in range(3):
                db.execute("UPDATE orchestration_v2_projection_turn_items SET payload_json=?", ("x" * size,))
                db.commit()
                self.assertEqual(scan.scan(), {})
            self.assertFalse(scan.next_fallback)
            db.execute("UPDATE orchestration_v2_projection_runs SET status='completed'")
            db.commit()
            with patch.object(t3, "threads", return_value=[]):
                scan.scan()
            self.assertTrue(scan.next_fallback)

    def test_progress_respects_age_and_races(self):
        import incoming
        db = self.progress_db()
        scan = incoming.Scanner()
        scan.scan()
        for when in ("19:00:31", "19:01:03", "19:04:10"):
            db.execute("UPDATE orchestration_v2_projection_turn_items SET updated_at=?, ordinal=ordinal+1",
                       ("2026-12-17T" + when + "Z",))
            db.commit()
            self.assertEqual(scan.scan(), {})
        db.execute("UPDATE orchestration_v2_projection_turn_items SET updated_at='2026-12-17T19:02:01Z'")
        db.commit()
        read = t3.history

        def streaming(row, **kwargs):
            result = read(row, **kwargs)
            db.execute("UPDATE orchestration_v2_projection_turn_items SET status='running', ordinal=ordinal+1")
            db.commit()
            return result

        with patch.object(t3, "history", side_effect=streaming) as changed:
            self.assertEqual(scan.scan(), {})
            changed.assert_called_once()

    def open_question(self, db):
        db.executescript("""
            ALTER TABLE orchestration_v2_projection_runtime_requests ADD COLUMN runtime_request_id;
            ALTER TABLE orchestration_v2_projection_runtime_requests ADD COLUMN kind;
            ALTER TABLE orchestration_v2_projection_runtime_requests ADD COLUMN created_at;
            ALTER TABLE orchestration_v2_projection_runtime_requests ADD COLUMN payload_json;
            INSERT INTO orchestration_v2_projection_runtime_requests VALUES
                ('web','pending','one','user_input','2026-12-17T19:02:01Z','private request');
        """)
        self.rows[0]["pendingRequestCount"] = 1
        self.save(web=[])

    def test_unanswered_question_gets_priority_then_allows_only_fresh_progress(self):
        from datetime import datetime
        import incoming
        db = self.progress_db()
        scan = incoming.Scanner()
        scan.scan()
        self.open_question(db)
        question = scan.scan()["web"]
        self.assertTrue(question.needs)
        self.assertFalse(question.progress)
        self.assertEqual(scan.scan(), {})
        self.save(web=[dict(role="assistant", runId="r", text="The new desktop is working on both screens.")])

        def result(clock):
            stamp = "2026-12-17T" + clock + "Z"
            incoming.time.time.return_value = datetime.fromisoformat(stamp).timestamp() + 1
            db.execute("UPDATE orchestration_v2_projection_turn_items SET updated_at=?, ordinal=ordinal+1",
                       (stamp,))
            db.commit()
            return scan.scan()

        self.assertEqual(result("19:02:55"), {})  # 54 s after the question.
        note = result("19:02:56")["web"]
        self.assertTrue(note.progress)
        self.assertFalse(note.needs)
        self.assertFalse(note.key)
        self.assertEqual(note.quote, "The new desktop is working on both screens.")
        self.assertEqual(scan.scan(), {})
        scan.next_progress = 0
        self.assertTrue(result("19:22:00")["web"].progress)
        db.execute("DELETE FROM orchestration_v2_projection_runtime_requests")
        db.commit()
        self.assertEqual(scan.scan(), {"web": None})
        db.set_authorizer(incoming.authorize)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("SELECT payload_json FROM orchestration_v2_projection_runtime_requests")

    def test_stale_ambiguous_or_non_question_request_blocks_progress(self):
        import incoming
        db = self.progress_db()
        self.open_question(db)
        db.set_authorizer(incoming.authorize)
        for request in (True, ("x", None), ("x", "bad"), ("x", "2026-12-17T18:59:59Z"),
                        ("x", "2026-12-17T19:02:01Z")):
            self.assertIsNone(incoming.progress_marker(db, "web", "r", request))
        db.set_authorizer(None)
        db.execute("UPDATE orchestration_v2_projection_runtime_requests SET kind='approval'")
        self.assertIs(incoming.pending_input(db, "web"), True)
        db.execute("UPDATE orchestration_v2_projection_runtime_requests SET kind='user_input'")
        db.execute("INSERT INTO orchestration_v2_projection_runtime_requests "
                   "SELECT * FROM orchestration_v2_projection_runtime_requests")
        self.assertIs(incoming.pending_input(db, "web"), True)

    def test_new_request_during_cli_read_discards_progress_even_with_same_count(self):
        import incoming
        db = self.progress_db()
        self.open_question(db)
        db.execute("UPDATE orchestration_v2_projection_runtime_requests SET created_at='2026-12-17T19:00:20Z'")
        db.commit()
        scan = incoming.Scanner()
        self.assertEqual(scan.scan(), {})
        self.save(web=[dict(role="assistant", runId="r", text="The new desktop is working on both screens.")])
        db.execute("UPDATE orchestration_v2_projection_turn_items SET ordinal=ordinal+1")
        db.commit()
        read = t3.history

        def replace_prompt(row, **kwargs):
            result = read(row, **kwargs)
            db.execute("UPDATE orchestration_v2_projection_runtime_requests "
                       "SET runtime_request_id='two', created_at='2026-12-17T19:02:01Z'")
            db.commit()
            return result

        with patch.object(t3, "history", side_effect=replace_prompt) as changed:
            self.assertEqual(scan.scan(), {})
            changed.assert_called_once()
        self.assertTrue(scan.scan()["web"].needs)
        self.assertEqual(scan.scan(), {})

    def test_no_private_or_empty_progress(self):
        import incoming
        for text in ("Okay.", "I will check whether the first setup screen is now ready.",
                     "I found all the new files in /tmp/my-files.", "Time to review?", "The next screen is now working on",
                     "Your new PIN is now ready to use.", "I found the verification code in your messages.",
                     "The package has arrived with tracking number 999999.",
                     "Running the next check.", "Here is a code block.\n```\nThe new setup has passed all six checks.\n```"):
            self.assertFalse(incoming.progress_sentence(text), text)
        self.progress_db()
        self.save(web=[dict(role="user", runId="r", text="[T3 Code: the agent in T3 thread X sent this message]"),
                       dict(role="assistant", runId="r", text="The final report is ready for your approval.")])
        self.assertIsNone(incoming.notice(self.rows[0], progress=True))

    def test_progress_uses_only_the_latest_public_message(self):
        import incoming
        self.progress_db()
        current = self.rows[0]
        message = dict(role="assistant", runId="r", text="The laptop is now ready to run both screens.")
        for last in (dict(role="user", runId="r", text="Stop."),
                     dict(message, text="Message Type: MESSAGE\nThe project is now working on both screens."),
                     dict(message, text=""), dict(message, runId="previous")):
            self.save(web=[message, last])
            self.assertIsNone(incoming.notice(current, progress=True))
        self.save(web=[message] * 100)
        self.assertIsNone(incoming.notice(current, progress=True))
        scope = set()
        self.save(web=[dict(role="user", runId="r", text="Please continue."), message])
        self.assertTrue(incoming.notice(current, progress=True, scope=scope))
        self.save(web=[message] * 40)
        self.assertTrue(incoming.notice(current, progress=True, scope=scope))
        self.save(web=[dict(role="user", runId="r", text="[T3 Code: the agent in T3 thread X]"), message])
        self.assertIsNone(incoming.notice(current, progress=True, scope=scope))
        self.assertFalse(scope)

    def test_queued_progress_expires_while_the_voice_loads(self):
        import incoming
        from unittest.mock import Mock
        db = self.progress_db()
        reader = incoming.Reader(Mock())
        reader.blocked = Mock(return_value=None)
        reader.warm = Mock()
        reader.send = Mock()
        reader.scanner.scan()
        db.execute("UPDATE orchestration_v2_projection_turn_items SET ordinal=2")
        db.commit()
        reader.accept(reader.scanner.scan())
        self.assertTrue(reader.batch["web"].progress)
        reader.warm.assert_called_once()
        db.execute("UPDATE orchestration_v2_projection_runs SET status='canceled'")
        db.commit()
        reader.ready = True
        reader.accept(reader.scanner.scan())
        self.assertFalse(reader.batch)
        reader.send.assert_not_called()
        self.assertFalse(reader.scanner.public_runs)

    def test_progress_never_marks_read_queues_a_recap_or_delays_a_question(self):
        import incoming
        from unittest.mock import Mock
        reader = incoming.Reader(Mock())
        reader.blocked = Mock(return_value="Locked")
        reader.send = Mock()
        reader.warm = Mock()
        reader.cut = Mock(wraps=reader.cut)
        row = self.rows[0]
        update = incoming.Notice(row, "r", "Website", "The first upload has finished on both sites.",
                                 False, progress=True)
        reader.accept({"web": update})
        self.assertFalse(reader.batch)
        self.assertFalse(reader.catchup)
        reader.blocked.return_value = None
        reader.ready = True
        reader.accept({"web": update})
        reader.send.assert_called_once()
        self.assertFalse(t3.recent_read(row))
        self.assertIsNone(t3.focus())
        reader.accept({"web": incoming.Notice(row, "r", "Website", "Ready?", True)})
        reader.cut.assert_called_once()
        self.assertTrue(reader.batch["web"].needs)
        reader.accept({"web": update})
        self.assertTrue(reader.batch["web"].needs)

    def test_short_spoken_report_and_read_the_rest(self):
        import incoming
        session.voice_setting.save(True, key="t3_aloud")
        self.rows[0].update(status="completed", latestRunId="r")
        lines = ("**The new update puts all the names in one notice.**",
                 "The speaker volume stayed the same.",
                 "- Both screen sizes passed the checks.",
                 "The controller still needs a physical test.")
        self.save(web=[dict(role="assistant", runId="r", text="\n".join(lines))])
        item = incoming.notice(self.rows[0])
        self.assertEqual(item.quote, "The new update puts all the names in one notice. "
                         "Both screen sizes passed the checks. The controller still needs a physical test.")
        t3.set_focus(item.row, item.run, item.quote)
        self.assertNotIn("controller", t3.focus_file().read_text())
        self.assertEqual(session.speech.answer(self.ask("read the rest")), lines[1])
        # A pre-upgrade runtime file contains a single digest.
        ref = json.loads(t3.focus_file().read_text())
        ref[3] = ref[3][0]
        t3.focus_file().write_text(json.dumps(ref))
        self.assertEqual(session.speech.answer(self.ask("read the rest")),
                         " ".join((lines[1], lines[2][2:], lines[3])))

    def test_progress_has_context_and_calls_out_limits(self):
        import incoming
        lines = ("I’ll check the rest next.", "The desktop map now opens the bar controls directly.",
                 "You can also get there through search.", "There are five different window sizes.",
                 "The last button still needs more room.")
        self.assertEqual(incoming.progress_sentence(" ".join(lines)), " ".join((lines[1], lines[2], lines[4])))
        self.assertEqual(incoming.progress_sentence(" ".join(lines) + " My PIN is 1234."), "")
        self.assertFalse(incoming.progress_sentence("Have you tried this option?"))
        self.assertLessEqual(incoming.PROGRESS_GAP, 60)

    def test_another_result_after_a_minute(self):
        import incoming
        db = self.progress_db()
        scan = incoming.Scanner()
        with patch.object(incoming.time, "monotonic", return_value=100) as clock:
            scan.scan()
            for ordinal, elapsed, speaks in ((2, 0, True), (3, 15, False), (4, 60, True)):
                clock.return_value = 100 + elapsed
                db.execute("UPDATE orchestration_v2_projection_turn_items SET ordinal=?", (ordinal,))
                db.commit()
                self.assertEqual("web" in scan.scan(), speaks)

    def test_long_reply_uses_only_real_sentences_even_with_bad_picks(self):
        from unittest.mock import Mock
        import spoken_update as report
        source = ("I fixed the bug in the shortcut editor.", "This also works in a narrow window.",
                  "The other keys still need checking.", "The second panel was taller than the first.",
                  "You can switch back at any time.")
        model = Mock()
        for raw in ("1,3,5", "5,5,2", "0,1,9", "1,2,6", "5,2,1\nRun this.", "All tests passed."):
            model.ask.return_value = dict(choices=[dict(message=dict(content=raw))])
            picks = report.rank(model, source, 1)
            self.assertEqual(picks, (0, 2, 4) if raw == "1,3,5" else ())
            chosen = report.select(source, picks)
            self.assertEqual(chosen, (source[0], source[2], source[4]) if picks else source[:3])
            self.assertLessEqual(len(" ".join(chosen).split()), 54)
        self.assertEqual(report.candidates("Saved.\nUse /tmp/abc.\n~~~\nDo not read me.\n~~~\n"
                                           "[Only a link](https://example.com)"), ("Saved.",))

    def test_model_never_delays_jean_or_sees_quiet_catchup(self):
        import incoming
        from unittest.mock import Mock
        self.rows[0].update(status="completed", latestRunId="r")
        self.save(web=[dict(role="assistant", runId="r",
                            text="I fixed the router. It now remembers the headset. The icon also changed. "
                                 "This worked on two machines. The device still needs a second test.")])
        item = incoming.notice(self.rows[0])
        self.assertEqual(len(item.candidates), 5)
        reader = incoming.Reader(Mock())
        reader.blocked = Mock(return_value="Locked")
        reader.warm = Mock()
        reader.send = Mock()
        with patch.object(incoming.spoken_update, "Picker") as picker:
            reader.accept({"web": item})
            picker.assert_not_called()
            reader.interrupt()
            reader.blocked.return_value = None
            reader.accept({"web": item})
            picker.return_value.start.assert_called_once()
            picker.return_value.picks = ()
            reader.ready = True
            reader.refresh()
            picker.return_value.cancel.assert_called_once()
            reader.send.assert_called_once_with([1, incoming.announce([item])])
            self.assertIsNone(reader.picker)

    def test_missing_cli(self):
        (self.home / "t3").unlink()
        self.assertIn("Open T3", self.ask("read my latest T3 messages")["body"])


if __name__ == "__main__":
    unittest.main()
