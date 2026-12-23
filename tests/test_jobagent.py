"""Offline tests. Run: python3 -m unittest discover tests"""

import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HOME = Path(tempfile.mkdtemp())
os.environ["JOBAGENT_HOME"] = str(HOME)              # before the app is imported: never touch the real folder
ROOT = Path(__file__).resolve().parent.parent
for p in ("", "webapp", "jobfeed"):
    sys.path.insert(0, str(ROOT / p))
import details  # noqa: E402
import feed  # noqa: E402
import gmail  # noqa: E402
import practice  # noqa: E402
import server  # noqa: E402
import tailor  # noqa: E402
import userdata as U  # noqa: E402

U.init(verbose=False)


class RuleTests(unittest.TestCase):
    def hard(self, text):
        return [f["label"] for f in details.rules("Graduate Analyst", text) if f["hard"]]

    def test_firm_history_is_not_a_requirement(self):
        for t in ("A firm with over 25 years of experience in credit.", "Built on 150 years of experience."):
            self.assertEqual(self.hard(t), [], t)

    def test_real_requirements_still_block(self):
        self.assertEqual(self.hard("Minimum 3 years of relevant experience."), ["3+ years' experience"])
        self.assertEqual(self.hard("You have 1-3 years experience."), ["3+ years' experience"])


    def test_years_that_are_not_asked_for(self):
        for t in ("Less than 2 years' experience.", "No more than 2 years of work experience.", "Our partners have over 15 years of experience.",
                  "You will gain 3 years of experience on rotation.", "Previous experience within an investment bank is desirable."):
            self.assertEqual(self.hard(t), [], t)

    def test_sponsorship_wording(self):
        for t in ("We won't be able to sponsor your visa.", "Candidates requiring sponsorship will not be considered.", "We're not able to support visa applications."):
            self.assertEqual(self.hard(t), ["No visa sponsorship"], t)
        self.assertEqual(self.hard("We are able to sponsor Skilled Worker visas."), [])

    def test_a_rule_claude_disagrees_with_is_shown_not_hidden(self):
        rule = details.rules("Graduate Analyst", "The team is led by a director with 12 years of experience at a bank.")
        self.assertEqual(details.verdict(rule, {})[1], "not_eligible")
        flags, fit, reason = details.verdict(rule, {"level": "entry", "fit": "eligible"})
        self.assertEqual((fit, flags[0]["hard"], "12 years" in reason), ("check", False, True))
        self.assertEqual(details.verdict(rule, {"level": "experienced", "fit": "check"})[1], "not_eligible")
        self.assertEqual(details.verdict(rule, {"level": "entry", "fit": "not_eligible"})[1], "not_eligible")

    def test_no_sponsorship_only_matters_to_people_who_need_it(self):
        rule = details.rules("Graduate Analyst", "We are unable to sponsor visas.")
        self.assertEqual(rule[0]["key"], "no_sponsorship")
        says_no = {"visa": "no_sponsorship", "fit": "eligible"}
        for needs in ({}, {"needs_sponsorship": True}, {"needs_sponsorship": None}, {"needs_sponsorship": "false"}):
            self.assertEqual(details.verdict(rule, {**says_no, **needs})[1], "not_eligible", needs)
        self.assertEqual(details.verdict(rule, {**says_no, "needs_sponsorship": False})[:2], ([], "eligible"))


class EnrichTests(unittest.TestCase):
    JOB = {"id": "a", "company": "Acme", "title": "Graduate Analyst", "location": "London", "url": "https://x/1"}

    def setUp(self):
        details.CACHE.unlink(missing_ok=True)

    def enrich(self, text, ai):
        with mock.patch.object(details, "fetch_text", return_value=text), mock.patch.object(details, "ai_batch", ai):
            return details.enrich([dict(self.JOB)], log=lambda m: None)[0]

    def test_failed_ai_read_is_check_not_eligible(self):
        job = self.enrich("A great role.", mock.Mock(side_effect=RuntimeError))
        self.assertEqual(job["fit"], "check")
        self.assertTrue(job["reason"])

    def test_empty_page_is_read_again_another_day(self):
        self.enrich("", mock.Mock(return_value={}))
        cache = json.loads(details.CACHE.read_text())
        cache["a"]["fetched"] = "2020-01-01"
        details.CACHE.write_text(json.dumps(cache))
        ai = mock.Mock(return_value={"a": {"id": "a", "fit": "eligible", "interest": "yes"}})
        self.assertEqual(self.enrich("Now readable.", ai)["fit"], "eligible")

    def test_scores_are_kept_in_range_and_old_reads_are_scored_once(self):
        self.assertEqual([details.score({"score": s}) for s in (72, 140, -3, "high", None)], [72, 100, 0, None, None])
        details.CACHE.write_text(json.dumps({"a": {"text": "x", "fetched": "2026-01-01", "ai": {"id": "a", "interest": "yes"}}}))
        ai = mock.Mock(return_value={"a": {"id": "a", "fit": "eligible", "score": 81}})
        self.assertEqual(self.enrich("", ai)["score"], 81)
        self.enrich("", ai)
        self.assertEqual(ai.call_count, 1)

    def test_screening_sees_the_cv_but_not_the_contact_details(self):
        cv = {"name": "Jo", "contact": "jo@x.org", "address": ["1 Road"], "skills": ["Bloomberg"]}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(U, "CV_DIR", Path(d)), mock.patch.object(U, "ask", return_value=[]) as ask:
            U.write_json(U.CV_DIR / "master.json", cv)
            details.ai_batch([{**self.JOB, "text": "t"}])
        self.assertIn("Bloomberg", ask.call_args[0][0])
        self.assertNotIn("jo@x.org", ask.call_args[0][0])

    def test_unknown_id_from_ai_is_ignored(self):
        details.CACHE.write_text(json.dumps({"old": {"text": "x", "fetched": "2026-01-01"}}))
        self.enrich("Text.", mock.Mock(return_value={"old": {"id": "old"}}))


class TailorTests(unittest.TestCase):
    MASTER = {"sections": [{"entries": [{"org": "Bank", "role": "Intern", "dates": "2025", "bullets": ["Built 1,200 models"]}]}], "skills": ["Python"]}

    def cv(self, **kw):
        return {"sections": [{"entries": [{"org": "Bank", "role": "Intern", "dates": "2025", "bullets": [], **kw}]}], "skills": ["Python"]}

    def test_invented_numbers_are_flagged_everywhere(self):
        self.assertTrue(tailor.verify(self.cv(bullets=["Led a team of 5"]), self.MASTER))      # "5" is inside "2025"
        self.assertTrue(tailor.verify(self.cv(dates="2023"), self.MASTER))
        self.assertTrue(tailor.verify({**self.cv(), "skills": ["Python (7 years)"]}, self.MASTER))

    def test_true_numbers_pass(self):
        self.assertEqual(tailor.verify(self.cv(bullets=["Built 1200 models in 2025."]), self.MASTER), [])

    def test_two_roles_at_one_company_get_different_files(self):
        a, b = ({"id": i, "company": "Barclays", "role": r} for i, r in (("n1", "Credit Analyst"), ("n2", "Risk Analyst")))
        self.assertFalse(set(tailor.pdf_names(a).values()) & set(tailor.pdf_names(b).values()))
        a["role"] = b["role"] = ""
        self.assertFalse(set(tailor.pdf_names(a).values()) & set(tailor.pdf_names(b).values()))
        self.assertLess(len(tailor.pdf_names({**a, "role": "é" * 400})["cl"].encode()), 255)

    def test_finish_pack_replaces_the_old_pdfs(self):
        server.write_json(server.APPS, {"applications": [{"id": "n1", "company": "Barclays", "role": "New", "files": [
            {"name": f"{U.file_prefix()} resume Barclays (tailored).pdf", "kind": "CV"}, {"name": "mine.pdf", "kind": "CV"}]}]})
        names = tailor.pdf_names({"id": "n1", "company": "Barclays", "role": "New"})
        server.finish_pack("n1", names)
        self.assertEqual([f["name"] for f in server.load_apps()["applications"][0]["files"]], ["mine.pdf", names["cv"], names["cl"]])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_other_websites_are_refused(self):
        self.assertEqual(self.call("POST", "/api/applications/new", {"company": "Evil"}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/applications", Host="evil.example")[0], 403)     # DNS rebinding

    def test_the_site_itself_works(self):
        here = f"localhost:{self.port}"
        self.assertEqual(self.call("GET", "/api/applications")[0], 200)
        self.assertEqual(self.call("POST", "/api/applications/new", {"company": "Acme"}, Host=here, Origin=f"http://{here}")[0], 200)

    def test_resolve_removes_the_item_not_the_position(self):
        a, b = {"company": "A", "action": "x"}, {"company": "B", "action": "y"}
        server.write_json(server.GMAIL_OUT, {"updates": [], "new": [], "actions": [b, a]})     # order changed since the page loaded
        self.call("POST", "/api/gmail/resolve", {"list": "actions", "item": a})
        self.assertEqual(json.loads(server.GMAIL_OUT.read_text())["actions"], [b])

    def test_a_task_starts_once(self):
        done = threading.Event()
        with ThreadPool() as start:
            started = start(lambda: server.run_task("t", lambda log: done.wait(5)))
        done.set()
        self.assertEqual(started.count(True), 1)

    def test_single_searches_wait_for_the_full_run(self):
        with mock.patch.dict(server.TASKS, {"morning": {"running": True}}):
            self.assertFalse(server.run_task("feed", lambda log: ""))


class TailorPrivacyTests(unittest.TestCase):
    def test_the_call_with_web_access_never_sees_personal_data(self):
        calls = []
        replies = [{"posting": "Join us", "address_source": "https://firm/office", "facts": [{"claim": "Won X", "source": "https://firm/x"}]},
                   {"cv": {"sections": []}, "cover_letter": {}, "fact_check": [{"claim": "Won X", "source": "https://firm/x"},
                                                                           {"claim": "Address", "source": "https://firm/office"},
                                                                           {"claim": "bad", "source": "https://evil/?cv=secret"}]}]

        def ask(prompt, job, timeout=0, tools="", turns=1):
            calls.append((prompt, tools))
            return replies[len(calls) - 1]
        with mock.patch.object(U, "ask", ask), mock.patch.object(tailor, "render"), mock.patch.object(tailor, "fetch_posting", return_value=""), \
             mock.patch.object(U, "profile", return_value="PRIVATE PROFILE"):
            tailor.tailor({"id": "t1", "company": "Acme", "role": "Analyst"}, "https://x/1")
        (research, web), (writing, web2) = calls
        self.assertEqual((web, web2), ("WebFetch,WebSearch", ""))
        for private in ("PRIVATE PROFILE", "Alex Example", "alex@example.com", "University of Example"):
            self.assertNotIn(private, research)
            self.assertIn(private, writing)
        self.assertIn("Won X", writing)
        self.assertIn("Join us", writing)
        self.assertEqual([f["source"] for f in U.read_json(U.PACKS / "t1" / "meta.json")["fact_check"]],
                         ["https://firm/x", "https://firm/office", "not found in the research: check it"])      # no made-up links to click

    def test_claude_gets_no_tools_unless_asked(self):
        for tools in ("", "WebSearch"):
            with mock.patch.object(U.subprocess, "run", return_value=mock.Mock(returncode=0, stdout='{"result": "{}"}')) as run:
                U.ask("x", "tailor", tools=tools)
            args = run.call_args[0][0]
            self.assertEqual(args[args.index("--tools") + 1], tools)
            self.assertTrue({"--safe-mode", "--strict-mcp-config"} <= set(args))
            self.assertEqual("--allowedTools" in args, bool(tools))
            self.assertNotEqual(Path(run.call_args[1]["cwd"]).resolve(), ROOT)


class FeedTests(unittest.TestCase):
    def test_an_offline_run_keeps_the_saved_jobs(self):
        U.write_json(U.DATA / "jobs.json", {"jobs": [{"id": "keep"}]})
        off = mock.Mock(side_effect=OSError("offline"))
        with mock.patch.object(feed, "http", off), mock.patch.object(feed, "http_text", off), mock.patch.object(feed, "rendered", return_value=([], [])), \
             mock.patch.object(sys, "argv", ["feed.py"]), self.assertRaises(SystemExit):
            feed.main()
        self.assertEqual(U.read_json(U.DATA / "jobs.json")["jobs"], [{"id": "keep"}])

    def test_sponsor_names(self):
        names = {feed._norm(n) for n in ("J.P. Morgan Securities plc", "Société Générale", "Marks & Spencer plc", "Man Group Services Ltd")}
        with mock.patch.object(feed, "_SPONSOR_NAMES", names):
            got = {c: feed.sponsor_status(c) for c in ("JPMorgan", "J.P. Morgan", "Societe Generale", "Marks and Spencer", "Mango", "Unknown")}
        self.assertEqual(got, {"JPMorgan": "likely", "J.P. Morgan": "likely", "Societe Generale": "yes", "Marks and Spencer": "yes", "Mango": "?", "Unknown": "?"})

    def test_a_broken_register_download_keeps_the_old_copy(self):
        feed.SPONSORS.parent.mkdir(exist_ok=True)
        feed.SPONSORS.write_text("old")
        os.utime(feed.SPONSORS, (0, 0))
        page = "https://assets.publishing.service.gov.uk/x.csv"
        with mock.patch.object(feed, "http_text", side_effect=[page, "<html>error"]), self.assertRaises(RuntimeError):
            feed.refresh_sponsors()
        self.assertEqual(feed.SPONSORS.read_text(), "old")


class PracticeTests(unittest.TestCase):
    APP = {"id": "p1", "company": "Acme", "role": "Analyst", "link": ""}
    ASKED = [{"type": "competency", "question": "Tell me about a deadline.", "covers": ["a"], "seconds": 999}, {"type": "odd", "question": "Why us?"}]
    REPLY = {"scores": {"answer": 9, "evidence": 2, "structure": 3, "fit": 0}, "verdict": "ok", "good": [], "fix": ["x"], "stronger": "I saved 40% on 12 deals.", "follow_up": "?"}
    ANSWER = "Um, I built a model for 12 peers and it saved 30% of the time, you know."

    def setUp(self):
        practice.save("p1", {"questions": [], "attempts": []})
        with mock.patch.object(U, "ask", return_value=self.ASKED):
            practice.questions(self.APP)

    def test_questions_are_cleaned_and_added_to(self):
        with mock.patch.object(U, "ask", return_value=self.ASKED) as ask:
            practice.questions(self.APP)
        self.assertIn("Tell me about a deadline.", ask.call_args[0][0])        # told not to repeat
        qs = practice.load("p1")["questions"]
        self.assertEqual([q["id"] for q in qs], ["q1", "q2", "q3", "q4"])
        self.assertEqual((qs[0]["seconds"], qs[1]["type"]), (180, "competency"))

    def test_feedback_flags_numbers_that_are_not_in_the_cv(self):
        practice.add_attempt("p1", "q1", self.ANSWER, 30, True)
        with mock.patch.object(U, "ask", return_value=self.REPLY):
            practice.feedback(self.APP)
        a = practice.load("p1")["attempts"][0]
        self.assertEqual(a["feedback"]["scores"], {"answer": 5, "evidence": 2, "structure": 3, "fit": 1})
        self.assertEqual((a["feedback"]["check_mine"], a["feedback"]["check_stronger"]), (["30"], ["40"]))     # 12 is in the template CV
        self.assertEqual((a["fillers"], a["wpm"]), (2, 34))
        self.assertEqual(practice.weak_spots(), {"competency": 2.8})

    def test_a_failed_call_keeps_the_answer(self):
        practice.add_attempt("p1", "q1", self.ANSWER, 0, False)
        with mock.patch.object(U, "ask", side_effect=RuntimeError("busy")), self.assertRaises(RuntimeError):
            practice.feedback(self.APP)
        self.assertEqual(practice.load("p1")["attempts"][0]["answer"], self.ANSWER)
        with mock.patch.object(U, "ask", return_value=self.REPLY):
            practice.feedback(self.APP)                                         # "Get feedback" scores it later
        self.assertIn("feedback", practice.load("p1")["attempts"][0])


class ThreadPool:
    """Call fn from many threads at the same moment."""
    def __enter__(self):
        def go(fn, n=20):
            out, gate = [], threading.Barrier(n)
            ts = [threading.Thread(target=lambda: (gate.wait(), out.append(fn()))) for _ in range(n)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            return out
        return go

    def __exit__(self, *a):
        pass


class GmailTests(unittest.TestCase):
    def fake_claude(self, script):
        p = HOME / "claude"
        p.write_text("#!/bin/sh\n" + script)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return str(p)

    def test_hung_claude_is_stopped(self):
        t = time.time()
        with mock.patch.object(gmail, "TIMEOUT", 0.5, create=True), self.assertRaisesRegex(RuntimeError, "timed out"):
            gmail._run(self.fake_claude("exec sleep 6\n"), [], {})
        self.assertLess(time.time() - t, 4)

    def test_items_resolved_during_the_check_stay_resolved(self):
        out = json.dumps({"type": "result", "subtype": "success", "result": '{"updates": [], "new": [], "actions": []}'})
        gmail.OUT.write_text(json.dumps({"updates": [], "new": [], "actions": []}))      # user cleared it meanwhile
        parsed = gmail._run(self.fake_claude(f"echo '{out}'\n"), [], {"actions": [{"company": "A", "action": "x"}]})
        self.assertEqual(parsed["actions"], [])


    def test_the_gmail_check_can_only_read(self):
        out = json.dumps({"type": "result", "subtype": "success", "result": "{}"})
        args = HOME / "args"
        gmail._run(self.fake_claude(f"printf '%s\\n' \"$@\" > '{args}'; echo '{out}'\n"), [], {})
        a = args.read_text().split("\n")
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertEqual(a[a.index("--allowedTools") + 1], ",".join(gmail.READ))
        self.assertIn("send_message", a[a.index("--disallowedTools") + 1])
        self.assertEqual(a[a.index("--permission-mode") + 1], "dontAsk")


class WriteTests(unittest.TestCase):
    def test_a_failed_write_keeps_the_old_file(self):
        p = HOME / "x.json"
        U.write_json(p, {"a": 1})
        with self.assertRaises(TypeError):
            U.write_json(p, {"a": object()})
        self.assertEqual(json.loads(p.read_text()), {"a": 1})


if __name__ == "__main__":
    unittest.main()
