#!/usr/bin/env python3
"""Build the static showcase for uig.me/labs into site/.

Reads labs/*/lab.conf, labs/*/README.md, labs/*/screenshots/, projects/*/ (project.conf, README.md,
screenshots/) and progress.jsonl. Never reads check.sh or solution/ (except for the final leak check, which
makes sure none of their content ended up in the output).

Usage: python3 tools/build_site.py [--progress PATH] [--out DIR]
"""

import argparse
import html
import json
import posixpath
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import markdown

REPO_URL = "https://github.com/estul-lachin/labs"
RAW_URL = "https://raw.githubusercontent.com/estul-lachin/labs/main"
# The visit counter is a pinned version with a Subresource Integrity hash; to update it, change both
# (openssl dgst -sha384 -binary count.vN.js | base64).
COUNTER_JS = "https://gc.zgo.at/count.v5.js"
COUNTER_SRI = "sha384-atnOLvQb9t+jTSipvd75X2yginT4PjVbqDdlJAmxMm+wYElFmeR6EmLP5bYeoRVQ"
# No inline scripts or styles anywhere. README images outside screenshots/ load from RAW_URL.
CSP = ("default-src 'none'; script-src https://gc.zgo.at; style-src 'self'; "
       "img-src 'self' https://raw.githubusercontent.com https://uig.goatcounter.com; "
       "connect-src https://uig.goatcounter.com; base-uri 'none'; form-action 'none'")
PROFILE_URL = "https://github.com/estul-lachin"
LINKEDIN_URL = "https://www.linkedin.com/in/estul-lachin"
OWNER = "Estul Lachin"
BYLINE = "Cybersecurity & SOC · Edmonton, AB"
SITE_URL = "https://uig.me/labs"
SITE_DESCRIPTION = ("Hands-on IT labs I have built and passed, each a resettable Docker environment "
                    "with automated checks.")

ROOT = Path(__file__).resolve().parent.parent
CATEGORIES = {
    "linux": "Linux",
    "network": "Network",
    "security": "Security",
    "web": "Web",
    "db": "Databases",
    "cloud": "Cloud",
    "misc": "Misc",
}
CONF_DEFAULTS = {
    "TITLE": "", "SUMMARY": "", "CATEGORY": "misc", "TAGS": "",
    "SERVICE": "main", "CLEANUP_CMD": "", "PUBLIC": "yes", "DATE": "",
}
MIN_LEAK_LINE = 20  # shorter lines (fi, }, set -e ...) are too generic to compare
SCREENSHOTS = "screenshots"  # per-lab folder, copied to the site as is
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_IMAGE_BYTES = 1024 * 1024  # larger screenshots get a warning: resize them first
ASSETS = ROOT / "tools" / "assets"  # favicons and the link-preview image, copied to the site root
HAS_PROJECTS = False  # set in main(); the Projects nav link only shows once there is one
OG_IMAGE = "og-image.png"  # 1200x630, rendered from tools/assets/og-image.html

e = html.escape


def fail(msg):
    print(f"build_site: error: {msg}", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------- inputs

CONF_LINE = re.compile(
    r"""^\s*([A-Z_][A-Z0-9_]*)=(?:"((?:[^"\\]|\\.)*)"|'([^']*)'|([^\s"'#]*))\s*(?:#.*)?$"""
)


def parse_conf(path):
    conf = dict(CONF_DEFAULTS)
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = CONF_LINE.match(line)
        if not m:
            print(f"build_site: warning: {path}:{no}: ignoring line {line!r}", file=sys.stderr)
            continue
        key, dq, sq, bare = m.groups()
        if dq is not None:
            value = re.sub(r'\\([\\"$`])', r"\1", dq)
        else:
            value = sq if sq is not None else bare
        conf[key] = value
    conf["SERVICE"] = conf["SERVICE"] or "main"
    conf["PUBLIC"] = conf["PUBLIC"] or "yes"
    return conf


def parse_time(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)  # -0600 -> -06:00
    return datetime.fromisoformat(s)


def load_progress(path):
    records = []
    if not path.exists():
        return records
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            rec["_time"] = parse_time(rec["passed_at"])
            rec["lab"] = str(rec["lab"])
        except (ValueError, KeyError, TypeError) as exc:
            fail(f"{path}:{no}: invalid progress record ({exc})")
        records.append(rec)
    return records


def load_labs(progress):
    labs = {}
    for conf_path in sorted((ROOT / "labs").glob("*/lab.conf")):
        name = conf_path.parent.name
        conf = parse_conf(conf_path)
        if conf["PUBLIC"] != "yes":
            continue
        readme = conf_path.parent / "README.md"
        passes = sorted((r for r in progress if r["lab"] == name), key=lambda r: r["_time"])
        labs[name] = {
            "name": name,
            "conf": conf,
            "readme": readme.read_text(encoding="utf-8") if readme.exists() else "",
            "passes": passes,
        }
    return labs


def load_projects():
    """Documented projects (no checks): public ones with a DATE, newest first."""
    projects = []
    for conf_path in sorted((ROOT / "projects").glob("*/project.conf")):
        conf = parse_conf(conf_path)
        if conf["PUBLIC"] != "yes" or not conf["DATE"].strip():
            continue
        readme = conf_path.parent / "README.md"
        projects.append({
            "name": conf_path.parent.name,
            "conf": conf,
            "readme": readme.read_text(encoding="utf-8") if readme.exists() else "",
        })
    return sorted(projects, key=lambda p: p["conf"]["DATE"], reverse=True)


# ---------------------------------------------------------------- README rendering

def clean_readme(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = text.splitlines()
    for i, line in enumerate(lines):  # drop the first H1: the page header shows the title
        if line.strip():
            if re.match(r"#\s", line):
                del lines[i]
            break
    # Drop "## " sections with an empty body (e.g. "My notes" before I write them).
    out, section = [], []
    for line in lines + ["## "]:
        if line.startswith("## "):
            if section and (not section[0].startswith("## ") or any(l.strip() for l in section[1:])):
                out.extend(section)
            section = [line]
        else:
            section.append(line)
    text = "\n".join(out)
    # Let markdown render inside <details> (hint lists), keeping it collapsible.
    text = re.sub(r"<details(?![^>]*markdown=)([^>]*)>", r'<details markdown="1"\1>', text)
    return text


def rewrite_links(body, base):
    """Point relative links in a README under base (labs/<name> or projects/<name>) at the repo on GitHub.

    Links into its screenshots/ folder stay relative: that folder is copied next to the page.
    Other relative images point at the raw file, since a GitHub blob URL is an HTML page, not an image.
    """
    def fix(m):
        attr, url = m.group(1), m.group(2)
        if re.match(r"^([a-z][a-z0-9+.-]*:|#|/)", url, re.I):
            return m.group(0)
        path = posixpath.normpath(posixpath.join(base, html.unescape(url)))
        if path.startswith(".."):
            return m.group(0)
        if path.startswith(f"{base}/{SCREENSHOTS}/"):
            return m.group(0)
        if attr == "src":
            return f'{attr}="{e(f"{RAW_URL}/{path}")}"'
        kind = "tree" if url.endswith("/") or path == base else "blob"
        return f'{attr}="{e(f"{REPO_URL}/{kind}/main/{path}")}"'
    return re.sub(r'\b(href|src)="([^"]*)"', fix, body)


def copy_screenshots(base, out):
    """Copy <base>/screenshots/ images (base = labs/<name> or projects/<name>) next to its page."""
    src = ROOT / base / SCREENSHOTS
    if not src.is_dir():
        return
    for f in sorted(src.rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        rel = f.relative_to(ROOT).as_posix()
        if f.suffix.lower() not in IMAGE_SUFFIXES:
            print(f"build_site: warning: {rel}: not an image ({', '.join(sorted(IMAGE_SUFFIXES))}), skipped",
                  file=sys.stderr)
            continue
        if f.stat().st_size > MAX_IMAGE_BYTES:
            print(f"build_site: warning: {rel} is {f.stat().st_size // 1024} KB; "
                  f"shrink it (./lab shot does that)", file=sys.stderr)
        dest = out / base / SCREENSHOTS / f.relative_to(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dest)


LIST_ITEM = re.compile(r"^( *)([-*+]|\d+[.)])( +)(?=\S)")


def normalize_lists(text):
    """Re-indent nested lists to the 4 spaces per level that Python-Markdown needs.

    The READMEs indent a nested list under its parent's text, as GitHub (CommonMark) expects: 3 spaces
    under "1. ", 2 under "- ". Python-Markdown would fold those items into the parent's paragraph.
    Also insert a blank line before a list item following a paragraph block, and turn fenced code blocks
    indented inside list items into indented code blocks (Python-Markdown only parses top-level fences).
    """
    out, stack, fence, blank, in_para = [], [], None, True, False  # stack: content column of open items
    for line in text.splitlines():
        body = line.lstrip(" ")
        indent = len(line) - len(body)
        if fence:
            f_mark, f_shift, f_depth, f_indent = fence
            if body.startswith(f_mark) and not body.strip(f_mark[0]).strip():
                if f_depth == 0:
                    out.append(" " * max(indent + f_shift, 0) + body)
                else:
                    out.append("")
                    blank = True
                    in_para = False
                fence = None
                continue
            if f_depth == 0:
                out.append(" " * max(indent + f_shift, 0) + body)
            elif not body:
                out.append("")
            else:
                rel = max(0, indent - f_indent)
                out.append(" " * (4 * (f_depth + 1) + rel) + body)
            continue
        if not body:
            out.append("")
            blank = True
            in_para = False
            continue
        item = LIST_ITEM.match(line)
        # A line belongs to the innermost item whose text column it reaches. One that does not reach it
        # only stays inside (a lazy continuation) when it directly follows text and is not an item itself.
        depth = sum(1 for col in stack if indent >= col)
        if depth < len(stack) and (blank or item or indent == 0):
            del stack[depth:]
        depth = min(depth, len(stack))
        m = re.match(r"(`{3,}|~{3,})", body)
        if m and depth > 0:
            if out and out[-1] != "":
                out.append("")
            fence = (m.group(1), 0, depth, indent)
            in_para = False
            blank = False
            continue
        if item and in_para and not blank:
            out.append("")
        base = stack[depth - 1] if depth else 0
        shift = 4 * depth - base
        out.append(" " * max(indent + shift, 0) + body)
        if item:
            stack.append(indent + len(item.group(2)) + len(item.group(3)))
            in_para = False
        elif m:
            fence = (m.group(1), shift, 0, indent)
            in_para = False
        elif body.startswith(("#", ">", "<")):
            in_para = False
        elif blank or depth == 0:
            in_para = True
        blank = False
    return "\n".join(out)


def normalize_headings(body):
    """Keep README headings at h2..h6 with no skipped levels, preserving sibling alignment."""
    stack = [(0, 1)]  # (original heading level, emitted heading level)

    def fix(m):
        raw = int(m.group(1))
        while len(stack) > 1 and stack[-1][0] >= raw:
            stack.pop()
        out = min(6, stack[-1][1] + 1)
        stack.append((raw, out))
        return f"<h{out}{m.group(2)}>{m.group(3)}</h{out}>"

    return re.sub(r"<h([1-6])([^>]*)>(.*?)</h\1>", fix, body, flags=re.S)


def render_readme(text, base):
    md = markdown.Markdown(extensions=["extra", "sane_lists"], output_format="html")
    body = rewrite_links(md.convert(normalize_lists(clean_readme(text))), base)
    body = normalize_headings(body)
    return re.sub(r'<th(?![^>]*\bscope=)([^>]*)>', r'<th scope="col"\1>', body)


# ---------------------------------------------------------------- pages

def fmt_date(dt):
    return dt.strftime("%Y-%m-%d")


def page(title, body, depth, current="", path="", description=SITE_DESCRIPTION):
    # depth = how deep the page sits below the site root; None = absolute links (404 page,
    # which GitHub Pages serves at any missing URL). path = the page's URL path, for link previews.
    is_404 = depth is None
    rel = "/labs/" if is_404 else "../" * depth
    nav = [("Labs", rel or "./", "home")]
    if HAS_PROJECTS or current == "projects":  # no nav link to an empty projects page
        nav.append(("Projects", f"{rel}projects/", "projects"))
    nav.append(("Timeline", f"{rel}timeline/", "timeline"))
    # this site's own pages, under the header shared with the other uig.me sites
    subnav = " · ".join(
        f'<a href="{href}"{" aria-current=\"page\"" if key == current else ""}>{label}</a>'
        for label, href, key in nav
    )
    full_title = f"{OWNER} · Hands-on IT labs" if title == "uig-lab" else f"{title} · {OWNER}"
    extra_head = ('<meta name="robots" content="noindex">' if is_404 else
                  f'<meta property="og:url" content="{e(f"{SITE_URL}/{path}")}">\n'
                  f'<link rel="canonical" href="{e(f"{SITE_URL}/{path}")}">')
    nav_curr = "" if is_404 else ' aria-current="page"'
    main_cls = "wrap notfound" if is_404 else "wrap"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<title>{e(full_title)}</title>
<meta name="description" content="{e(description)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{OWNER} · uig.me/labs">
<meta property="og:title" content="{e(full_title)}">
<meta property="og:description" content="{e(description)}">
{extra_head}
<meta property="og:image" content="{SITE_URL}/{OG_IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{OWNER}: hands-on IT labs">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{rel}favicon.svg" type="image/svg+xml">
<link rel="icon" href="{rel}favicon.ico" sizes="32x32">
<link rel="apple-touch-icon" href="{rel}apple-touch-icon.png">
<link rel="stylesheet" href="{rel}style.css">
<!-- Privacy-friendly visit counter (no cookies): https://uig.goatcounter.com -->
<script data-goatcounter="https://uig.goatcounter.com/count" async src="{COUNTER_JS}"
  integrity="{COUNTER_SRI}" crossorigin="anonymous"></script>
</head>
<body>
<a class="skip-link" href="#main">Skip to content</a>
<header class="site-header">
  <div class="wrap">
    <div class="crumb"><a class="brand" href="https://uig.me/">{OWNER}</a><a class="section" href="{rel or './'}">Practice labs</a></div>
    <nav>
      <a href="https://uig.me/#work"{nav_curr}>Work</a>
      <a href="https://uig.me/writing/">Writing</a>
      <a href="https://uig.me/about/">About</a>
      <a href="https://uig.me/Estul-Lachin-Resume.pdf">Résumé</a>
    </nav>
  </div>
</header>
<main class="{main_cls}" id="main">
<p class="subnav">{subnav}</p>
{body}
</main>
<footer class="site-footer">
  <div class="wrap">
    <a href="mailto:hello@uig.me">hello@uig.me</a> ·
    <a href="{LINKEDIN_URL}">LinkedIn</a> ·
    <a href="{PROFILE_URL}">GitHub</a> ·
    <a href="{REPO_URL}">Source</a>
  </div>
</footer>
</body>
</html>
"""


def tags_html(conf):
    tags = conf["TAGS"].split()
    if not tags:
        return ""
    return '<ul class="tags">' + "".join(f"<li>{e(t)}</li>" for t in tags) + "</ul>"


def category_name(cat):
    return CATEGORIES.get(cat, cat.capitalize() or "Misc")


NOT_CHECKED = ('<span class="badge" title="Written up by me; there is no automated check for it">'
               "Documented project · not auto-checked</span>")


def project_card(p, rel, heading="h3"):
    c = p["conf"]
    return (f'<article class="card"><{heading}><a href="{rel}projects/{e(p["name"])}/">{e(c["TITLE"] or p["name"])}</a></{heading}>'
            f'<p>{e(c["SUMMARY"])}</p>{tags_html(c)}'
            f'<p class="status project">Documented {e(c["DATE"])}</p></article>')


def build_home(labs, projects):
    passed = [l for l in labs.values() if l["passes"]]
    parts = [
        '<section class="intro">',
        "<h1>Hands-on IT labs</h1>",
        f'<p class="byline">{e(OWNER)} · {e(BYLINE)}</p>',
        "<p>Security investigations, detection tests and hands-on IT practice.</p>",
        "</section>",
    ]
    latest = max((p["_time"] for l in passed for p in l["passes"]), default=None)
    stats = [f'<div class="stat"><span class="num">{len(passed)}</span>'
             f'<span class="label">{"lab" if len(passed) == 1 else "labs"} passed</span></div>']
    if projects:
        stats.append(f'<div class="stat"><span class="num">{len(projects)}</span>'
                     f'<span class="label">documented {"project" if len(projects) == 1 else "projects"}</span></div>')
    if latest:
        stats.append(f'<div class="stat"><span class="num">{fmt_date(latest)}</span>'
                     f'<span class="label">latest pass</span></div>')
    parts.append('<section class="stats">' + "".join(stats) + "</section>")

    if projects:
        parts.append('<section class="category" id="projects"><h2>Documented projects</h2>'
                     '<p class="lead">I documented these projects with notes and screenshots. '
                     'I verified the results manually.</p>'
                     f'<div class="cards">{"".join(project_card(p, "") for p in projects)}</div></section>')
    parts.append('<details class="archive"><summary>Learning archive · '
                 f'{len(passed)} passed labs</summary>')
    # Only passed labs count; unpassed labs are never shown or counted.
    cats = sorted({l["conf"]["CATEGORY"] for l in passed},
                  key=lambda c: list(CATEGORIES).index(c) if c in CATEGORIES else 99)
    rows = []
    for cat in cats:
        done = sum(1 for l in passed if l["conf"]["CATEGORY"] == cat)
        rows.append(f'<li><a href="#cat-{e(cat)}">{e(category_name(cat))}'
                    f'<span class="count">{done}</span></a></li>')
    if rows:
        parts.append('<section><h2 class="small-heading">Passed by category</h2>'
                     '<ul class="by-category">' + "".join(rows) + "</ul></section>")

    if not passed:
        parts.append('<p class="empty">No labs passed yet. Check back soon.</p>')
    for cat in cats:
        in_cat = sorted((l for l in passed if l["conf"]["CATEGORY"] == cat),
                        key=lambda l: l["passes"][0]["_time"], reverse=True)
        if not in_cat:
            continue
        cards = []
        for l in in_cat:
            c, n = l["conf"], len(l["passes"])
            times = f' · {n} passes' if n > 1 else ""
            cards.append(
                f'<article class="card"><h3><a href="labs/{e(l["name"])}/">{e(c["TITLE"] or l["name"])}</a></h3>'
                f'<p>{e(c["SUMMARY"])}</p>{tags_html(c)}'
                f'<p class="status">✓ Passed {fmt_date(l["passes"][0]["_time"])}{times}</p></article>'
            )
        parts.append(f'<section class="category" id="cat-{e(cat)}"><h2>{e(category_name(cat))}</h2>'
                     f'<div class="cards">{"".join(cards)}</div></section>')
    parts.append("</details>")
    return page("uig-lab", "\n".join(parts), 0, "home")


def build_lab(lab):
    c, passes, name = lab["conf"], lab["passes"], lab["name"]
    latest = passes[-1]
    meta = [f'<span>{e(category_name(c["CATEGORY"]))}</span>']
    checks = "".join(f"<li>{e(str(d))}</li>" for d in latest.get("checks", []))
    body = f"""<article class="lab">
<header class="lab-header">
  <p class="meta">{" · ".join(meta)}</p>
  <h1>{e(c["TITLE"] or name)}</h1>
  <p class="summary">{e(c["SUMMARY"])}</p>
  {tags_html(c)}
</header>
<aside class="record">
  <dl>
    <div><dt>First pass</dt><dd>{fmt_date(passes[0]["_time"])}</dd></div>
    <div><dt>Latest pass</dt><dd>{fmt_date(latest["_time"])}</dd></div>
    <div><dt>Passes</dt><dd>{len(passes)}</dd></div>
  </dl>
  <a href="{e(f"{REPO_URL}/tree/main/labs/{name}")}">View the lab on GitHub →</a>
</aside>
<div class="readme">
{render_readme(lab["readme"], f"labs/{name}")}
</div>
<section class="checks">
  <h2>Checks passed</h2>
  <p class="note">From my latest pass on {fmt_date(latest["_time"])}: {latest.get("pass", len(latest.get("checks", [])))}/{latest.get("total", "?")}</p>
  <ul>{checks}</ul>
</section>
</article>"""
    return page(c["TITLE"] or name, body, 2, path=f"labs/{name}/",
                description=c["SUMMARY"] or SITE_DESCRIPTION)


def build_project(p):
    c, name = p["conf"], p["name"]
    meta = [f'<span>{e(category_name(c["CATEGORY"]))}</span>']
    body = f"""<article class="lab">
<header class="lab-header">
  <p class="meta">{" · ".join(meta)}</p>
  <h1>{e(c["TITLE"] or name)}</h1>
  <p class="summary">{e(c["SUMMARY"])}</p>
  {tags_html(c)}
  {NOT_CHECKED}
</header>
<aside class="record">
  <dl>
    <div><dt>Documented</dt><dd>{e(c["DATE"])}</dd></div>
  </dl>
  <a href="{e(f"{REPO_URL}/tree/main/projects/{name}")}">View the project on GitHub →</a>
</aside>
<div class="readme">
{render_readme(p["readme"], f"projects/{name}")}
</div>
</article>"""
    return page(c["TITLE"] or name, body, 2, path=f"projects/{name}/",
                description=c["SUMMARY"] or SITE_DESCRIPTION)


def build_projects_index(projects):
    if projects:
        items = f'<div class="cards">{"".join(project_card(p, "../", heading="h2") for p in projects)}</div>'
    else:
        items = '<p class="empty">No documented projects yet.</p>'
    body = ("<h1>Documented projects</h1>\n"
            '<p class="lead">Work that can\'t be a Docker lab with automated checks, such as VM-based home '
            "labs, written up with notes and screenshots. These are not auto-checked; the labs are.</p>\n"
            + items)
    return page("Projects", body, 1, "projects", path="projects/")


def build_timeline(labs):
    events = sorted(((p, l) for l in labs.values() for p in l["passes"]),
                    key=lambda x: x[0]["_time"], reverse=True)
    if not events:
        items = '<p class="empty">No passes yet.</p>'
    else:
        rows = []
        for p, l in events:
            rows.append(
                f'<li><time datetime="{e(p["passed_at"])}">{fmt_date(p["_time"])}</time>'
                f'<a href="../labs/{e(l["name"])}/">{e(l["conf"]["TITLE"] or l["name"])}</a>'
                f'<span class="count">{e(str(p.get("pass", "")))}/{e(str(p.get("total", "")))} checks</span></li>'
            )
        items = '<ol class="timeline">' + "".join(rows) + "</ol>"
    body = f'<h1>Timeline</h1>\n<p class="lead">Every lab pass, newest first. Redoing a lab counts too.</p>\n{items}'
    return page("Timeline", body, 1, "timeline", path="timeline/")


def build_summary(labs, projects):
    """Counts for other sites (uig.me reads it; Pages allows cross-origin reads).

    Same rule as the pages: only passed labs are counted, projects are never passes.
    """
    passed = [l for l in labs.values() if l["passes"]]
    latest = max((p["_time"] for l in passed for p in l["passes"]), default=None)
    cats = {}
    for l in passed:
        name = category_name(l["conf"]["CATEGORY"])
        cats[name] = cats.get(name, 0) + 1
    return json.dumps({
        "labs_passed": len(passed),
        "latest_pass": fmt_date(latest) if latest else None,
        "categories": cats,
        "projects": len(projects),
    }, indent=1) + "\n"


def build_404():
    body = '<h1>Not found</h1><p>That page does not exist. <a href="/labs/">Back to the labs</a>.</p>'
    return page("Not found", body, None)


# ---------------------------------------------------------------- leak check

def leak_check(out):
    """Fail if any line of a check.sh or solution/ file appears in the built site."""
    secrets = set()
    for f in list((ROOT / "labs").glob("*/check.sh")) + list((ROOT / "labs").glob("*/solution/**/*")):
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if len(line) >= MIN_LEAK_LINE:
                    secrets.add(line)
    problems = []
    for f in out.rglob("*"):
        rel = f.relative_to(out).as_posix()
        if f.name == "check.sh" or "solution" in rel.split("/"):
            problems.append(f"{rel}: forbidden file")
        if f.is_file() and f.suffix.lower() not in IMAGE_SUFFIXES:
            raw = f.read_text(encoding="utf-8", errors="replace")
            text = raw + "\n" + html.unescape(raw)
            for s in secrets:
                if s in text:
                    problems.append(f"{rel}: contains {s!r}")
    if problems:
        fail("check or solution content would be published:\n  " + "\n  ".join(problems))


# ---------------------------------------------------------------- main

def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Build the uig.me/labs showcase.")
    ap.add_argument("--progress", type=Path, default=ROOT / "progress.jsonl",
                    help="progress file to read (default: progress.jsonl)")
    ap.add_argument("--out", type=Path, default=ROOT / "site", help="output directory (default: site/)")
    args = ap.parse_args()

    labs = load_labs(load_progress(args.progress))
    projects = load_projects()
    global HAS_PROJECTS
    HAS_PROJECTS = bool(projects)
    out = args.out.resolve()
    if out == ROOT or ROOT.is_relative_to(out):
        fail(f"refusing to write into {out}")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    write(out / "index.html", build_home(labs, projects))
    write(out / "projects" / "index.html", build_projects_index(projects))
    write(out / "timeline" / "index.html", build_timeline(labs))
    write(out / "404.html", build_404())
    shutil.copyfile(ROOT / "tools" / "site.css", out / "style.css")
    for f in ASSETS.iterdir():
        if f.is_file() and f.suffix != ".html":  # .html files are image sources, not pages
            shutil.copyfile(f, out / f.name)
    passed = [l for l in labs.values() if l["passes"]]
    for lab in passed:
        write(out / "labs" / lab["name"] / "index.html", build_lab(lab))
        copy_screenshots(f"labs/{lab['name']}", out)
    for p in projects:
        write(out / "projects" / p["name"] / "index.html", build_project(p))
        copy_screenshots(f"projects/{p['name']}", out)

    urls = [f"{SITE_URL}/{page.relative_to(out).as_posix()[:-len('index.html')]}"
            for page in sorted(out.rglob("index.html"))]
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               + "".join(f"  <url><loc>{e(url)}</loc></url>\n" for url in urls)
               + "</urlset>\n")
    write(out / "sitemap.xml", sitemap)
    write(out / "summary.json", build_summary(labs, projects))
    leak_check(out)
    print(f"Built {out}: {len(passed)} of {len(labs)} public labs passed, "
          f"{sum(len(l['passes']) for l in labs.values())} passes, {len(projects)} documented projects.")


if __name__ == "__main__":
    main()
