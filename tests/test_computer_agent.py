"""Offline tests: computer agent, voice wake word, mail/calendar, scheduler.

Run:  python -m unittest tests.test_computer_agent -v
No network, microphone, or real personal data: OS calls are mocked and
all files/databases live in temp directories.
"""
import io
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis import computer, mailcal, scheduler, voice
from jarvis.computer import ComputerError
from jarvis.mailcal import MailCalError
from jarvis.scheduler import Scheduler, SchedulerError
from jarvis.store import Store
from jarvis.voice import VoiceError

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)  # Wednesday


def completed(stdout="", stderr="", returncode=0):
    return types.SimpleNamespace(stdout=stdout, stderr=stderr,
                                 returncode=returncode)


class CloseAppTests(unittest.TestCase):
    def test_close_requires_confirmation(self):
        with self.assertRaises(ComputerError) as ctx:
            computer.close_app("notepad")
        self.assertIn("নিশ্চিতকরণ", str(ctx.exception))

    def test_close_windows_taskkill(self):
        with patch.object(computer, "_platform", return_value="win32"), \
                patch("jarvis.computer.subprocess.run",
                      return_value=completed()) as run:
            self.assertIn("notepad", computer.close_app(
                "notepad", confirmed=True))
        self.assertEqual(run.call_args[0][0],
                         ["taskkill", "/IM", "notepad.exe"])

    def test_close_linux_pkill_and_not_running(self):
        with patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.subprocess.run",
                      return_value=completed(returncode=1)):
            with self.assertRaises(ComputerError):
                computer.close_app("gedit", confirmed=True)

    def test_close_protected_process_refused(self):
        with self.assertRaises(ComputerError):
            computer.close_app("svchost", confirmed=True)


class OpenSearchTests(unittest.TestCase):
    def test_open_url_adds_https(self):
        with patch("jarvis.computer.webbrowser.open",
                   return_value=True) as open_mock:
            result = computer.open_url("example.com/page")
        open_mock.assert_called_once_with("https://example.com/page")
        self.assertIn("https://example.com/page", result)

    def test_open_url_rejects_bad_scheme(self):
        with self.assertRaises(ComputerError):
            computer.open_url("ftp://example.com")

    def test_search_web_quotes_query(self):
        with patch("jarvis.computer.webbrowser.open",
                   return_value=True) as open_mock:
            computer.search_web("troyee purchase entry")
        self.assertIn("q=troyee+purchase+entry", open_mock.call_args[0][0])

    def test_search_web_unknown_engine(self):
        with self.assertRaises(ComputerError):
            computer.search_web("x", engine="altavista")


class ClipboardTests(unittest.TestCase):
    def test_clipboard_via_pyperclip(self):
        fake = types.SimpleNamespace(paste=lambda: "হ্যালো",
                                     copy=MagicMock())
        with patch.object(computer, "_optional_module", return_value=fake):
            self.assertEqual(computer.get_clipboard(), "হ্যালো")
            computer.set_clipboard("abc")
        fake.copy.assert_called_once_with("abc")

    def test_clipboard_linux_xclip(self):
        with patch.object(computer, "_optional_module", return_value=None), \
                patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.shutil.which",
                      side_effect=lambda name: "/usr/bin/" + name
                      if name == "xclip" else None), \
                patch("jarvis.computer.subprocess.run",
                      return_value=completed(stdout="copied text")) as run:
            self.assertEqual(computer.get_clipboard(), "copied text")
            computer.set_clipboard("hello")
        self.assertEqual(run.call_args[1]["input"], "hello")

    def test_clipboard_unavailable_bengali_error(self):
        with patch.object(computer, "_optional_module", return_value=None), \
                patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.shutil.which", return_value=None):
            with self.assertRaises(ComputerError) as ctx:
                computer.get_clipboard()
        self.assertIn("pyperclip", str(ctx.exception))


class VolumeBrightnessTests(unittest.TestCase):
    def test_volume_linux_pactl(self):
        outputs = {
            ("pactl", "get-sink-volume"): completed(
                stdout="Volume: front-left: 32768 /  50% / -18.06 dB"),
            ("pactl", "get-sink-mute"): completed(stdout="Mute: yes"),
        }

        def fake_run(args, **kwargs):
            return outputs.get(tuple(args[:2]), completed())

        with patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.shutil.which",
                      side_effect=lambda n: "/usr/bin/pactl"
                      if n == "pactl" else None), \
                patch("jarvis.computer.subprocess.run", side_effect=fake_run):
            self.assertEqual(computer.get_volume(),
                             {"level": 50, "muted": True, "backend": "pactl"})
            self.assertIn("70%", computer.set_volume(70))
            self.assertEqual(computer.set_mute(True), "Muted")

    def test_volume_windows_pycaw(self):
        fake = MagicMock()
        fake.GetMasterVolumeLevelScalar.return_value = 0.4
        fake.GetMute.return_value = 0
        with patch.object(computer, "_platform", return_value="win32"), \
                patch.object(computer, "_windows_volume", return_value=fake):
            self.assertEqual(computer.get_volume()["level"], 40)
            computer.set_volume(25)
            computer.set_mute(False)
        fake.SetMasterVolumeLevelScalar.assert_called_once_with(0.25, None)
        fake.SetMute.assert_called_once_with(0, None)

    def test_volume_level_validation_and_unavailable(self):
        with self.assertRaises(ComputerError):
            computer.set_volume(101)
        with patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.shutil.which", return_value=None):
            with self.assertRaises(ComputerError) as ctx:
                computer.get_volume()
        self.assertIn("pycaw", str(ctx.exception))

    def test_brightness_linux_brightnessctl(self):
        with patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.shutil.which",
                      side_effect=lambda n: "/usr/bin/brightnessctl"
                      if n == "brightnessctl" else None), \
                patch("jarvis.computer.subprocess.run",
                      return_value=completed(
                          stdout="intel_backlight,backlight,600,60%,1000")):
            self.assertEqual(computer.get_brightness()["level"], 60)
            self.assertIn("80%", computer.set_brightness(80))

    def test_brightness_unavailable_graceful(self):
        with patch.object(computer, "_platform", return_value="darwin"):
            with self.assertRaises(ComputerError):
                computer.set_brightness(50)


class FileAndProcessTests(unittest.TestCase):
    def test_rename_with_undo_record_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "old.txt"
            source.write_text("x")
            with self.assertRaises(ComputerError):
                computer.rename_file(source, "new.txt")  # unconfirmed
            with Store(base / "db.sqlite") as store:
                record = computer.rename_file(
                    source, "new.txt", confirmed=True, store=store)
                self.assertTrue((base / "new.txt").exists())
                self.assertEqual(store.audit_entries()[0]["action"],
                                 "file_rename")
            computer.undo_rename(record)
            self.assertTrue(source.exists())

    def test_rename_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "a.txt").write_text("a")
            (base / "b.txt").write_text("b")
            with self.assertRaises(ComputerError):
                computer.rename_file(base / "a.txt", "b.txt", confirmed=True)
            self.assertEqual((base / "b.txt").read_text(), "b")

    def test_delete_to_trash_requires_confirmation_and_send2trash(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "junk.txt"
            target.write_text("x")
            with self.assertRaises(ComputerError):
                computer.delete_to_trash(target)
            with patch.object(computer, "_send2trash_fn", return_value=None):
                with self.assertRaises(ComputerError) as ctx:
                    computer.delete_to_trash(target, confirmed=True)
            self.assertIn("Send2Trash", str(ctx.exception))
            self.assertTrue(target.exists())  # never permanently deleted
            trashed = []
            with patch.object(computer, "_send2trash_fn",
                              return_value=trashed.append):
                computer.delete_to_trash(target, confirmed=True)
            self.assertEqual(trashed, [str(target)])

    def test_screenshot_delegates_to_vision(self):
        with patch("jarvis.vision.capture_screenshot",
                   return_value=Path("shot.png")) as capture:
            self.assertEqual(computer.screenshot("shot.png"),
                             Path("shot.png"))
        capture.assert_called_once_with("shot.png")

    def test_list_processes_linux_ps(self):
        ps_output = "  101  5.0  1.0 python3\n  102 50.0  2.0 troyee\n"
        with patch.object(computer, "_optional_module", return_value=None), \
                patch.object(computer, "_platform", return_value="linux"), \
                patch("jarvis.computer.subprocess.run",
                      return_value=completed(stdout=ps_output)):
            rows = computer.list_processes()
        self.assertEqual(rows[0]["name"], "troyee")  # busiest first
        self.assertEqual(rows[0]["pid"], 102)

    def test_list_processes_windows_tasklist_parse(self):
        rows = computer._parse_tasklist_csv(
            '"notepad.exe","1234","Console","1","10,000 K"\n')
        self.assertEqual(rows, [{"pid": 1234, "name": "notepad.exe",
                                 "cpu_percent": None,
                                 "memory_percent": None}])

    def test_computer_status_shape(self):
        status = computer.computer_status()
        for key in ("platform", "pyperclip", "pycaw", "send2trash"):
            self.assertIn(key, status)


class VoiceTests(unittest.TestCase):
    def test_match_wake_word_whole_word_only(self):
        self.assertEqual(voice.match_wake_word("Hey Jarvis, open Troyee"),
                         "jarvis")
        self.assertIsNone(voice.match_wake_word("jarvison is a name"))
        self.assertEqual(voice.match_wake_word("জার্ভিস শোনো"), "জার্ভিস")

    def test_command_after_wake_word(self):
        self.assertEqual(
            voice.command_after_wake_word("Jarvis, open Troyee"),
            "open Troyee")
        self.assertEqual(voice.command_after_wake_word("open Troyee"), "")

    def test_voice_status_includes_wake_word(self):
        status = voice.voice_status()
        self.assertIn("wake_word", status)
        self.assertIn("jarvis", status["wake_words"])

    def _fake_sr(self, heard):
        fake = types.ModuleType("speech_recognition")

        class WaitTimeoutError(Exception):
            pass

        class UnknownValueError(Exception):
            pass

        fake.WaitTimeoutError = WaitTimeoutError
        fake.UnknownValueError = UnknownValueError
        recognizer = MagicMock()
        recognizer.listen.return_value = object()
        recognizer.recognize_google.side_effect = heard
        fake.Recognizer = lambda: recognizer
        fake.Microphone = MagicMock(
            return_value=MagicMock(__enter__=lambda s: object(),
                                   __exit__=lambda *a: False))
        return fake

    def test_listen_for_wake_word_hears_it(self):
        fake = self._fake_sr(["some noise", "jarvis open troyee"])
        with patch.dict(sys.modules, {"speech_recognition": fake}):
            self.assertEqual(voice.listen_for_wake_word(timeout=10),
                             "jarvis")

    def test_listen_for_wake_word_missing_dep(self):
        with patch.dict(sys.modules, {"speech_recognition": None}):
            with self.assertRaises(VoiceError):
                voice.listen_for_wake_word(timeout=1)

    def test_speak_rate_and_lang(self):
        engine = MagicMock()
        bengali = types.SimpleNamespace(
            id="voice-bn", name="Bengali Voice", languages=["bn-BD"])
        engine.getProperty.return_value = [bengali]
        fake = types.ModuleType("pyttsx3")
        fake.init = lambda: engine
        with patch.dict(sys.modules, {"pyttsx3": fake}):
            voice.speak("আসসালামু আলাইকুম", rate=160, lang="bn-BD")
        engine.setProperty.assert_any_call("rate", 160)
        engine.setProperty.assert_any_call("voice", "voice-bn")
        engine.say.assert_called_once()

    def test_speak_empty_text(self):
        with self.assertRaises(VoiceError):
            voice.speak("   ")


RAW_MAIL = (
    b"From: Supplier <supplier@example.com>\r\n"
    b"To: jasmin@example.com\r\n"
    b"Subject: =?utf-8?b?4KaH4Kao4Kat4Kav4Ka84KeH4Ka4?=\r\n"
    b"Date: Wed, 23 Dec 2026 10:00:00 +0600\r\n"
    b"Message-ID: <abc@example.com>\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
    + "বিল পাঠানো হয়েছে।".encode("utf-8") + b"\r\n"
)


class MailCalParseTests(unittest.TestCase):
    def test_parse_email_headers_and_body(self):
        parsed = mailcal.parse_email_message(RAW_MAIL)
        self.assertEqual(parsed["subject"], "ইনভয়েস")
        self.assertIn("supplier@example.com", parsed["from"])
        self.assertEqual(parsed["message_id"], "<abc@example.com>")
        self.assertIn("বিল", parsed["body"])

    def test_build_imap_search_escapes_quotes(self):
        self.assertEqual(mailcal.build_imap_search('a"b'),
                         '(OR SUBJECT "a\\"b" FROM "a\\"b")')
        self.assertEqual(mailcal.build_imap_search(" "), "ALL")

    def test_build_email_message(self):
        message = mailcal.build_email_message(
            "a@example.com", "হ্যালো", "body text", "me@example.com")
        self.assertEqual(message["To"], "a@example.com")
        self.assertIn("body text", message.get_content())

    def test_icalendar_round_trip(self):
        start = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
        ical = mailcal.build_icalendar(
            "Supplier meeting, Dhaka", start, start + timedelta(hours=1),
            description="Bring; invoices", location="Office",
            uid="test-1@jarvis", now=NOW)
        self.assertIn("BEGIN:VEVENT", ical)
        self.assertIn("DTSTART:20261224T090000Z", ical)
        events = mailcal.parse_icalendar_events(ical)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "Supplier meeting, Dhaka")
        self.assertEqual(events[0]["description"], "Bring; invoices")
        self.assertEqual(events[0]["start"], start)

    def test_mail_status_masks_secrets(self):
        env = {"JARVIS_IMAP_HOST": "imap.example.com",
               "JARVIS_IMAP_USER": "jasmin@example.com",
               "JARVIS_IMAP_PASSWORD": "secret-password",
               "JARVIS_SMTP_HOST": "smtp.example.com",
               "JARVIS_SMTP_USER": "jasmin@example.com",
               "JARVIS_SMTP_PASSWORD": "secret-password"}
        status = mailcal.mail_status(env)
        self.assertTrue(status["imap_configured"])
        self.assertNotIn("secret-password", str(status))
        self.assertEqual(status["imap_user"], "j***@example.com")
        self.assertEqual(mailcal.mail_status({})["missing"][0],
                         "JARVIS_IMAP_HOST")

    def test_calendar_status_unconfigured(self):
        status = mailcal.calendar_status({})
        self.assertFalse(status["configured"])
        self.assertIn("JARVIS_CALDAV_URL", status["missing"])


class MailCalOperationTests(unittest.TestCase):
    def test_unconfigured_mail_errors_bengali(self):
        cfg = mailcal.MailConfig()
        with self.assertRaises(MailCalError) as ctx:
            mailcal.list_recent_mail(config=cfg)
        self.assertIn("JARVIS_IMAP_HOST", str(ctx.exception))

    def test_send_mail_refuses_unconfirmed(self):
        with self.assertRaises(MailCalError):
            mailcal.send_mail("a@example.com", "Hi", "body")

    def test_send_mail_mocked_smtp(self):
        cfg = mailcal.MailConfig(smtp_host="smtp.example.com", smtp_port=587,
                                 smtp_user="me@example.com",
                                 smtp_password="pw")
        server = MagicMock()
        server.__enter__ = lambda s: server
        server.__exit__ = lambda *a: False
        with patch("jarvis.mailcal.smtplib.SMTP",
                   return_value=server) as smtp:
            result = mailcal.send_mail("a@example.com", "Hi", "body",
                                       confirmed=True, config=cfg)
        smtp.assert_called_once()
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("me@example.com", "pw")
        server.send_message.assert_called_once()
        self.assertIn("a@example.com", result)

    def test_list_recent_mail_mocked_imap(self):
        cfg = mailcal.MailConfig(imap_host="imap.example.com",
                                 imap_user="me@example.com",
                                 imap_password="pw")
        conn = MagicMock()
        conn.select.return_value = ("OK", [b"2"])
        conn.search.return_value = ("OK", [b"1 2"])
        conn.fetch.side_effect = [
            ("OK", [(b"2 (RFC822)", RAW_MAIL), b")"]),
            ("OK", [(b"1 (RFC822)", RAW_MAIL), b")"]),
        ]
        with patch("jarvis.mailcal.imaplib.IMAP4_SSL",
                   return_value=conn) as factory:
            messages = mailcal.list_recent_mail(limit=2, config=cfg)
        factory.assert_called_once_with("imap.example.com", 993)
        conn.login.assert_called_once_with("me@example.com", "pw")
        self.assertEqual([m["id"] for m in messages], ["2", "1"])
        conn.logout.assert_called_once()

    def test_add_event_refuses_unconfirmed_and_bad_times(self):
        with self.assertRaises(MailCalError):
            mailcal.add_event("Meet", "2026-12-24T09:00",
                              "2026-12-24T10:00")
        with self.assertRaises(MailCalError):
            mailcal.add_event("Meet", "2026-12-24T10:00",
                              "2026-12-24T09:00", confirmed=True)

    def _fake_caldav(self, saved):
        ical = mailcal.build_icalendar(
            "Existing", NOW + timedelta(days=1),
            NOW + timedelta(days=1, hours=1), uid="e1@jarvis", now=NOW)
        calendar = MagicMock()
        calendar.date_search.return_value = [
            types.SimpleNamespace(data=ical)]
        calendar.save_event.side_effect = saved.append
        fake = types.ModuleType("caldav")
        fake.DAVClient = lambda **kwargs: types.SimpleNamespace(
            principal=lambda: types.SimpleNamespace(
                calendars=lambda: [calendar]))
        return fake

    def test_calendar_list_and_add_mocked_caldav(self):
        cfg = mailcal.CalendarConfig(url="https://cal.example.com",
                                     user="me", password="pw")
        saved = []
        with patch.dict(sys.modules, {"caldav": self._fake_caldav(saved)}), \
                patch("jarvis.mailcal.importlib.util.find_spec",
                      return_value=object()):
            events = mailcal.list_events(days=7, config=cfg, now=NOW)
            added = mailcal.add_event(
                "New meeting", "2026-12-25T09:00+00:00",
                "2026-12-25T10:00+00:00", confirmed=True, config=cfg)
        self.assertEqual(events[0]["title"], "Existing")
        self.assertEqual(added["title"], "New meeting")
        self.assertIn("SUMMARY:New meeting", saved[0])


class ScheduleParseTests(unittest.TestCase):
    def test_daily_next_run(self):
        self.assertEqual(scheduler.next_run_for("daily 11:00", after=NOW),
                         NOW.replace(hour=11))
        self.assertEqual(scheduler.next_run_for("daily 09:00", after=NOW),
                         NOW.replace(hour=9) + timedelta(days=1))

    def test_weekly_next_run(self):
        # NOW is Wednesday; next Monday 09:00 is 5 days later.
        result = scheduler.next_run_for("weekly mon 09:00", after=NOW)
        self.assertEqual(result.weekday(), 0)
        self.assertEqual(result, datetime(2026, 12, 28, 9, 0,
                                          tzinfo=timezone.utc))

    def test_every_interval(self):
        self.assertEqual(
            scheduler.next_run_for("every 30 minutes", after=NOW),
            NOW + timedelta(minutes=30))
        self.assertEqual(scheduler.next_run_for("every 2 hours", after=NOW),
                         NOW + timedelta(hours=2))
        self.assertEqual(scheduler.next_run_for("every 45m", after=NOW),
                         NOW + timedelta(minutes=45))

    def test_once_iso_and_date_only(self):
        self.assertEqual(
            scheduler.next_run_for("2026-12-24T09:00+00:00", after=NOW),
            datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc))
        parsed = scheduler.parse_schedule("2026-12-24")
        self.assertEqual(parsed["at"].hour, 9)

    def test_bad_specs_raise_bengali_error(self):
        for spec in ("", "whenever", "weekly funday 09:00", "daily 25:99"):
            with self.assertRaises(SchedulerError, msg=spec):
                scheduler.parse_schedule(spec)


class SchedulerStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sched = Scheduler(Path(self.tmp.name) / "schedule.db")

    def tearDown(self):
        self.sched.close()
        self.tmp.cleanup()

    def test_add_list_remove(self):
        task_id = self.sched.add_task("Morning", "reminder", "Wake up",
                                      "daily 07:00", now=NOW)
        tasks = self.sched.list_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "Morning")
        self.assertTrue(tasks[0]["enabled"])
        self.assertTrue(self.sched.remove_task(task_id))
        self.assertEqual(self.sched.list_tasks(), [])

    def test_shell_task_requires_confirmation(self):
        with self.assertRaises(SchedulerError):
            self.sched.add_task("Backup", "shell", "echo hi", "daily 22:00",
                                now=NOW)
        task_id = self.sched.add_task("Backup", "shell", "echo hi",
                                      "daily 22:00", confirmed=True, now=NOW)
        self.assertTrue(self.sched.get_task(task_id)["confirmed"])

    def test_unknown_action_rejected(self):
        with self.assertRaises(SchedulerError):
            self.sched.add_task("X", "explode", "", "daily 07:00", now=NOW)

    def test_run_due_advances_recurring_and_disables_once(self):
        self.sched.add_task("Daily", "reminder", "hi", "daily 09:00",
                            now=NOW - timedelta(days=1))
        self.sched.add_task("Once", "reminder", "bye",
                            "2026-12-23T09:00+00:00", now=NOW)
        self.sched.add_task("Future", "reminder", "later", "daily 23:00",
                            now=NOW)
        ran = []
        results = self.sched.run_due(
            now=NOW, executor=lambda task: ran.append(task["name"]) or "ok")
        self.assertEqual(sorted(ran), ["Daily", "Once"])
        self.assertTrue(all(r["ok"] for r in results))
        by_name = {t["name"]: t for t in self.sched.list_tasks()}
        self.assertTrue(by_name["Daily"]["enabled"])
        self.assertGreater(by_name["Daily"]["next_run"],
                           NOW.isoformat(timespec="seconds"))
        self.assertFalse(by_name["Once"]["enabled"])

    def test_run_due_failure_still_advances(self):
        self.sched.add_task("Boom", "reminder", "x", "every 30 minutes",
                            now=NOW - timedelta(hours=1))

        def failing(task):
            raise RuntimeError("nope")

        results = self.sched.run_due(now=NOW, executor=failing)
        self.assertFalse(results[0]["ok"])
        self.assertIn("nope", results[0]["output"])
        self.assertEqual(self.sched.due_tasks(NOW), [])

    def test_default_executor_shell_unconfirmed_refused(self):
        with self.assertRaises(SchedulerError):
            scheduler.default_executor(
                {"name": "x", "action": "shell", "payload": "echo hi",
                 "confirmed": False})

    def test_default_executor_reminder_uses_notify_fn(self):
        seen = []
        output = scheduler.default_executor(
            {"name": "x", "action": "reminder", "payload": "Drink water"},
            notify_fn=lambda title, msg: seen.append((title, msg)))
        self.assertEqual(seen, [("JARVIS reminder", "Drink water")])
        self.assertIn("Drink water", output)

    def test_notify_print_fallback(self):
        with patch.object(scheduler, "_optional_module", return_value=None), \
                patch("jarvis.scheduler.shutil.which", return_value=None):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                backend = scheduler.notify("Title", "Message")
        self.assertEqual(backend, "print")
        self.assertIn("Message", buffer.getvalue())

    def test_run_daemon_reminders_and_tasks(self):
        base = Path(self.tmp.name)
        with Store(base / "jarvis.db") as store:
            store.add_reminder("Call supplier", NOW - timedelta(minutes=5))
            store.add_reminder("Future thing", NOW + timedelta(days=1))
            self.sched.add_task("Task reminder", "reminder", "Check stock",
                                "2026-12-23T09:30+00:00", now=NOW)
            shown, sleeps = [], []
            iterations = scheduler.run_daemon(
                poll_seconds=5,
                notify_fn=lambda title, msg: shown.append(msg),
                max_iterations=2, scheduler=self.sched, store=store,
                sleep_fn=sleeps.append, now_fn=lambda: NOW)
            self.assertEqual(iterations, 2)
            self.assertEqual(sleeps, [5])  # no sleep after last iteration
            self.assertIn("Call supplier", shown)
            self.assertIn("Check stock", shown)
            self.assertEqual(shown.count("Call supplier"), 1)  # completed
            remaining = [r["text"] for r in store.list_reminders()]
            self.assertEqual(remaining, ["Future thing"])

    def test_default_db_path_jarvis_home(self):
        import os
        with patch.dict(os.environ, {"JARVIS_HOME": "/tmp/jarvis-home"}):
            os.environ.pop("JARVIS_SCHEDULE_DB", None)
            self.assertEqual(scheduler.default_schedule_db_path(),
                             Path("/tmp/jarvis-home/schedule.db"))


if __name__ == "__main__":
    unittest.main()
