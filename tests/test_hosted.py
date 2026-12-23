"""The hosted page repeats a little Python logic in JavaScript. These tests run both on the same input. Needs Node."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("JOBAGENT_HOME", tempfile.mkdtemp())
ROOT = Path(__file__).resolve().parent.parent
for p in ("hosted", "webapp", "jobfeed", ""):
    sys.path.insert(0, str(ROOT / p))
import build  # noqa: E402
import details  # noqa: E402
import docs  # noqa: E402
import gmail  # noqa: E402
import practice  # noqa: E402
import tailor  # noqa: E402
import userdata as U  # noqa: E402

CV = json.loads((U.TEMPLATES / "cv" / "master.json").read_text())
ODD = {**CV, "name": "Zoë O'Neil <b>&", "address": [], "sections": CV["sections"] + [
    {"title": "Other & more", "entries": [{"org": "New Firm", "bullets": ["Grew sales 1,234.5% to £12m.", " ", "Kept 200000 rows"]}]}]}
CL = {"company": "A & B", "address_lines": ["1 Road", ""], "date": "01/02/2027", "paragraphs": ["It's \"fine\".", " "]}


@unittest.skipUnless(shutil.which("node"), "Node isn't installed")
class SameAsPython(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        (cls.dir / "data.json").write_text(json.dumps(build.data()))

    def js(self, expression, *args):
        code = f"const h=require({json.dumps(str(ROOT / 'hosted' / 'hosted.js'))});const a=JSON.parse(process.argv[1]);console.log(JSON.stringify({expression}))"
        r = subprocess.run(["node", "-e", code, json.dumps(args)], capture_output=True, text=True, env={**os.environ, "HOSTED_DATA": str(self.dir / "data.json")})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_documents(self):
        for cv in (CV, ODD):
            self.assertIn(self.js("h.cvBody(a[0])", cv), docs.cv_html(cv))
            self.assertIn(self.js("h.clBody(a[0],a[1])", cv, CL), docs.cl_html(cv, CL))

    def test_invented_facts_are_flagged_the_same(self):
        self.assertEqual(self.js("h.verify(a[0],a[1])", ODD, CV), tailor.verify(ODD, CV))
        self.assertTrue(tailor.verify(ODD, CV))

    def test_prompts_fill_in_the_same(self):
        values = dict(name="{x} $& Jo", company="C", role="R", type="technical", question="Q?", covers="a; b", cv="{}", how="", answer="{{hi}}")
        self.assertEqual(self.js("h.fmt(a[0],a[1])", practice.FEEDBACK, values), practice.FEEDBACK.format(**values))

    def test_the_answer_is_found_inside_prose(self):
        for text, want in (('See [1] and {this}.\n```json\n{"a": ["]}", "\\""]}\n```\nSources: [2]', {"a": ["]}", '"']}), ('Here: [{"a": 1}] [3]', [{"a": 1}]), ("None found: []", [])):
            self.assertEqual(U.find_json(text), want)
            self.assertEqual(self.js("h.findJson(a[0])", text), want)
        self.assertIsNone(self.js("h.findJson(a[0])", '[1] {"a": '))
        self.assertRaises(RuntimeError, U.find_json, '[1] {"a": ')

    def test_gmail_merge(self):
        old = {"updates": [{"id": "1", "stage": "Applied"}, {"id": "2"}], "new": [{"company": "A", "role": "R"}], "actions": []}
        new = {"updates": [{"id": "1", "stage": "Interview"}], "new": [{"company": "a", "role": "r"}, {"company": "B"}], "warning": "w"}
        self.assertEqual(self.js("h.mergeMail(a[0],a[1])", old, new), gmail.merge(old, new))

    def test_a_web_result_is_never_called_eligible(self):
        self.assertEqual(self.js("h.verdict(a[0])", {"fit": "eligible"})[1], "check")
        self.assertEqual(self.js("h.verdict(a[0])", {"fit": "eligible", "visa": "no_sponsorship"})[1], "not_eligible")

    def test_no_sponsorship_rule_matches_python(self):
        for needs in ({}, {"needs_sponsorship": True}, {"needs_sponsorship": "false"}, {"needs_sponsorship": False}):
            ai = {"visa": "no_sponsorship", "fit": "check", **needs}
            self.assertEqual(self.js("h.verdict(a[0])", ai)[1], details.verdict([], ai)[1], needs)

    def test_a_search_plan_never_names_the_person(self):
        me = {"name": "Jo Lee", "master": {"sections": [{"entries": [{"org": "University of Bath"}]}]}}
        plan = {"searches": ["2027 M&A analyst, London", "Jobs for Jo", "Graduates of the University of Bath", "call 07700900123", 7, "Credit analyst, Leeds"], "firms": ["Lazard", "UBS"], "skip": "ask jo@x.org"}
        self.assertEqual(self.js("h.safePlan(a[0],a[1])", plan, me), {"searches": ["2027 M&A analyst, London", "Credit analyst, Leeds"], "firms": ["Lazard", "UBS"], "skip": ""})
        self.assertIsNone(self.js("h.safePlan(a[0],a[1])", {"searches": ["Jo"]}, me))

    def test_found_roles_are_counted_once_and_closed_ones_dropped(self):
        job = lambda **k: {"company": "UBS", "title": "Analyst 2027", "url": "https://ubs.com/1", **k}
        found = [job(url="https://uk.indeed.com/1"), job(title="analyst - 2027"), job(title="Closed", open="no"), job(title="Past", deadline="2026-12-01", url="https://ubs.com/3"),
                 job(title="Known", url="https://ubs.com/4"), job(title="Bad link", url="javascript:x"), None]
        self.assertEqual(self.js("h.newJobs(a[0],a[1],a[2])", found, [job(title="KNOWN", url="https://ubs.com/9")], "2026-12-23"), [job()])

    def test_a_role_stays_until_it_closes(self):
        for j, want in (({"deadline": "2027-02-01", "date": "2026-10-01"}, True), ({"deadline": "2026-12-22", "date": "2026-12-20"}, False),
                        ({"deadline": "", "date": "2026-10-01", "seen": "2026-12-20"}, True), ({"deadline": "", "date": "2026-10-01"}, False)):
            self.assertEqual(self.js("h.stillOpen(a[0],a[1])", j, "2026-12-23"), want, j)

    def test_the_page_loads_only_files_that_exist(self):
        out = build.build(self.dir / "dist")
        page = (out / "index.html").read_text()
        self.assertNotIn("/static/", page)
        for f in ("app.css", "hosted.css", "data.js", "hosted.js", "app.js"):
            self.assertIn(f'"{f}"', page)
            self.assertTrue((out / f).exists())


class ExportTests(unittest.TestCase):
    def test_the_example_person_is_never_exported(self):
        home = Path(tempfile.mkdtemp())
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "jobagent.py"), *a], env={**os.environ, "JOBAGENT_HOME": str(home)}, check=True, capture_output=True)
        run("init")
        run("export", str(home / "x.json"))
        self.assertIsNone(json.loads((home / "x.json").read_text())["setup"]["master"])
        (home / "cv" / "master.json").write_text(json.dumps({**CV, "name": "Real Person"}))
        run("export", str(home / "x.json"))
        self.assertEqual(json.loads((home / "x.json").read_text())["setup"]["master"]["name"], "Real Person")
        self.assertEqual((home / "x.json").stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
