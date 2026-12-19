"""Build a GitHub Pages demo from the real public catalogue, without a backend."""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.recommender import load_schemes
from backend.chatbot import FLOW, STATES_AND_TERRITORIES, SKIP_ANSWERS, INTEREST_TERMS, NON_INTEREST_ANSWERS


def snapshot():
    return dict(schemes=load_schemes(ROOT / "data/government_schemes.csv"),
                flow=FLOW, states=STATES_AND_TERRITORIES, skip=sorted(SKIP_ANSWERS),
                interestTerms=sorted(INTEREST_TERMS), nonInterests=sorted(NON_INTEREST_ANSWERS))


def build(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "static", output / "static", dirs_exist_ok=True)
    page = (ROOT / "templates/index.html").read_text()
    page = re.sub(r"\{\{ url_for\('static', filename='([^']+)'\) \}\}", r"./static/\1", page)
    page = page.replace('<script defer src="./static/js/script.js"></script>',
                        '<script defer src="./static/js/snapshot.js"></script>\n'
                        '  <script defer src="./static/js/api.js"></script>\n'
                        '  <script defer src="./static/js/script.js"></script>')
    page = page.replace('<main id="main" class="container">',
                        '<main id="main" class="container">\n'
                        '<div class="notice" style="margin:16px 0"><strong>Instant browser demo.</strong> All matching runs locally from the bundled catalogue. '
                        'Your shortlist is separate from the server workspace. <a href="https://government-scheme-recommender.onrender.com/">Open full Flask + SQLite application →</a></div>')
    page = page.replace("Answers are sent only to calculate recommendations, not stored in the application database.",
                        "Answers stay in this browser tab and are not stored or sent to a server.")
    page = page.replace("Saves are stored on the server and tied to this browser for up to 30 days after your last change. Free-host restarts may reset the workspace.",
                        "Only saved scheme IDs and statuses are stored locally in this browser. Clearing browser site data removes them; this workspace does not sync with the live service.")
    assert "{{" not in page and "static/js/api.js" in page
    (output / "index.html").write_text(page, encoding="utf-8")
    js = output / "static/js/script.js"
    source = js.read_text()
    start = source.index("async function api(url, options={}) {")
    end = source.index("function toast(", start)
    source = source[:start] + "async function api(url, options={}) {\n  return window.staticSarkariApi(url, options);\n}\n" + source[end:]
    js.write_text(source, encoding="utf-8")
    shutil.copyfile(ROOT / "static_fallback/api.js", output / "static/js/api.js")
    (output / "static/js/snapshot.js").write_text("window.SARKARI_SNAPSHOT = " + json.dumps(snapshot(), ensure_ascii=True) + ";\n", encoding="utf-8")
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "_site")
