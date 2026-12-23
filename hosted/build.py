"""Build the hosted version: the same website, run as a private page on claude.ai instead of on your Mac.

Usage: python3 hosted/build.py [folder]      (default: hosted/dist)
The page is webapp/static plus hosted.js, which answers the requests webapp/server.py answers locally.
Prompts, templates and document styles are copied from the Python code here, so there is one copy to edit.
"""

import base64
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in ("", "webapp", "jobfeed"):
    sys.path.insert(0, str(ROOT / p))
import details  # noqa: E402
import docs  # noqa: E402
import gmail  # noqa: E402
import practice  # noqa: E402
import tailor  # noqa: E402
import userdata as U  # noqa: E402

ABOUT = ("Job Agent: a private tracker for graduate job applications. Finds and screens roles, tailors a one-page CV and "
         "cover letter to a posting, checks Gmail for recruiter replies, and runs interview practice with feedback.")
JSPDF = ('<script src="https://cdn.jsdelivr.net/npm/jspdf@3.0.4/dist/jspdf.umd.min.js" crossorigin="anonymous" '
         'integrity="sha384-5D+9rOA7QhIVVlbglgjfeZ3vcuDz3a+TTrJbV3qiZqHpkTOTowdlTqQXF8E8pw/j"></script>')


def data():
    template = lambda name: (U.TEMPLATES / name).read_text()
    font = lambda name: base64.b64encode((HERE / "fonts" / f"EBGaramond-{name}.ttf").read_bytes()).decode()
    return {
        "prompts": {"research": tailor.RESEARCH, "tailor": tailor.PROMPT, "questions": practice.QUESTIONS, "feedback": practice.FEEDBACK,
                    "screen": details.AI_PROMPT, "gmail": gmail.PROMPT},
        "dream": json.loads((U.DEFAULTS / "filters.json").read_text())["dream_firms"],
        "types": practice.TYPES, "scores": practice.SCORES, "fillers": practice.FILLERS, "gmailDays": gmail.DAYS,
        "profile": template("profile.md"), "master": json.loads(template("cv/master.json")), "advisor": template("cv/tailoring_prompt.md"),
        "cvCss": docs.CV_CSS, "clCss": docs.CL_CSS, "fontLink": docs.FONTS, "fit": docs.FIT,
        "fonts": {"normal": font("Regular"), "bold": font("Bold"), "italic": font("Italic")},
    }


def build(out):
    static = ROOT / "webapp" / "static"
    out.mkdir(parents=True, exist_ok=True)
    page = (static / "index.html").read_text().replace("/static/", "")
    page = re.sub(r"<script>try .*?</script>\n", "", page)                                     # claude.ai sets the theme
    page = page.replace("</title>", f'</title>\n<meta name="claude:search" content="{ABOUT}">')
    page = page.replace("</head>", '<link rel="stylesheet" href="hosted.css">\n</head>')
    page = page.replace('<script src="app.js">', f'{JSPDF}\n<script src="data.js"></script>\n<script src="hosted.js"></script>\n<script src="app.js">')
    (out / "index.html").write_text(page)
    for f in (static / "app.css", static / "app.js", HERE / "hosted.js", HERE / "hosted.css"):
        shutil.copy(f, out / f.name)
    (out / "data.js").write_text("window.HOSTED_DATA = " + json.dumps(data(), ensure_ascii=False) + ";\n")
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "dist"))
