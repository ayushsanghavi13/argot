#!/usr/bin/env python3
"""Build argot.press from _content/ and _templates/.

    python _tools/build.py                 build the site into the repo root
    python _tools/build.py --preview       build the *launched* site into _preview/ (not published)
    python _tools/build.py --serve         same as --preview, then serve it at http://localhost:8000
    python _tools/build.py extract 1       draft article text for issue 1 from its PDF

While "launched" is false in _content/site.json, a normal build writes only the
coming-soon homepage and the site-wide files (404, sitemap, robots, manifest,
security.txt). --preview always builds the full site so it can be checked first.

Requires: pip install -r _tools/requirements.txt
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

import markdown
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "_content"
TEMPLATES = ROOT / "_templates"
ISSUES_SRC = CONTENT / "issues"

# Files and folders the build owns in the output directory. Anything else is left alone.
GENERATED_FILES = ["index.html", "404.html", "sitemap.xml", "robots.txt", "site.webmanifest",
                   "feed.xml", ".well-known/security.txt"]
GENERATED_DIRS = ["about", "issues"]

PAGE_WIDTHS = {"thumb": 240, "md": 900, "lg": 1800}   # rendered page image widths (px)
WEBP_QUALITY = 84


# --------------------------------------------------------------------------- helpers

def rmtree(path: Path):
    """shutil.rmtree that copes with OneDrive marking synced folders read-only."""
    import os, stat
    def force(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onexc=force) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=force)


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def front_matter(text: str):
    """Split '---\\nkey: value\\n---\\nbody' into (dict, body). Values are plain strings."""
    meta = {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return meta, text
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta, m.group(2)


def md_to_html(text: str) -> str:
    return markdown.markdown(text, extensions=["extra", "smarty", "sane_lists"],
                             output_format="html")


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text)).strip()


def human_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def page_range(a, b) -> str:
    return f"page {a}" if a == b else f"pages {a}–{b}"


def page_label(issue: dict, n: int) -> str:
    """The page's name as printed: an explicit label ("Cover"), else its folio, else its PDF number.
    issue.json "folio_one" is the PDF page that carries the printed page number 1."""
    labels = issue.get("page_labels", {})
    if str(n) in labels:
        return labels[str(n)]
    if issue.get("folio_one") and n >= issue["folio_one"]:
        return str(n - issue["folio_one"] + 1)
    return str(n)


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


# --------------------------------------------------------------------------- PDF → pages

def pdf_pages(pdf_path: Path):
    """Yield (page, clip_rect) for every *magazine page* in the PDF.

    InDesign can export single pages or spreads. A landscape PDF page is treated as a
    spread and split down the middle, so either export works.
    """
    import pymupdf
    doc = pymupdf.open(pdf_path)
    out = []
    for page in doc:
        r = page.rect
        if r.width > r.height * 1.05:            # spread → two pages
            mid = r.x0 + r.width / 2
            out.append((page, pymupdf.Rect(r.x0, r.y0, mid, r.y1)))
            out.append((page, pymupdf.Rect(mid, r.y0, r.x1, r.y1)))
        else:
            out.append((page, r))
    return doc, out


def render_issue_images(issue: dict, src_dir: Path, out_dir: Path, bg: str):
    """Render every page at several widths as WebP, plus cover and share images.
    Skips work when the PDF hasn't changed since the last render."""
    import pymupdf
    from PIL import Image

    pdf = src_dir / issue["source_pdf"]
    if not pdf.exists():
        sys.exit(f"Missing PDF for issue {issue['number']}: {pdf}")

    pages_dir = out_dir / "pages"
    stamp_file = pages_dir / ".source"
    digest = file_hash(pdf) + ":" + json.dumps(PAGE_WIDTHS) + str(WEBP_QUALITY)
    doc, pages = pdf_pages(pdf)
    meta = []

    fresh = not (stamp_file.exists() and stamp_file.read_text() == digest)
    if fresh:
        if pages_dir.exists():
            rmtree(pages_dir)
        pages_dir.mkdir(parents=True)
        print(f"  rendering {len(pages)} pages from {pdf.name} …")

    for i, (page, clip) in enumerate(pages, start=1):
        name = f"p{i:03d}"
        if fresh:
            scale = PAGE_WIDTHS["lg"] / clip.width
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            for key, w in PAGE_WIDTHS.items():
                h = round(img.height * w / img.width)
                im = img if w == img.width else img.resize((w, h), Image.LANCZOS)
                im.save(pages_dir / f"{name}-{key}.webp", "WEBP", quality=WEBP_QUALITY, method=6)
            if i == 1:
                cover = img
                cover.save(out_dir / "cover.jpg", "JPEG", quality=88, optimize=True, progressive=True)
        lg_h = round(clip.height * PAGE_WIDTHS["lg"] / clip.width)
        meta.append({"n": i, "name": name, "w": PAGE_WIDTHS["lg"], "h": lg_h})

    if fresh:
        make_share_image(Image.open(out_dir / "cover.jpg"), out_dir / "og.jpg", bg)
        stamp_file.write_text(digest)
    doc.close()
    return meta


def make_share_image(page_img, dest: Path, bg: str, size=(1200, 630)):
    """1200×630 social card: the page centred on the site background."""
    from PIL import Image, ImageFilter
    W, H = size
    canvas = Image.new("RGB", size, bg)
    h = H - 60
    w = round(page_img.width * h / page_img.height)
    im = page_img.convert("RGB").resize((w, h), Image.LANCZOS)
    shadow = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 60), (20, 24, 20 + w, 24 + h))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10))
    x, y = (W - w) // 2, (H - h) // 2
    canvas.paste(shadow, (x - 20, y - 20), shadow)
    canvas.paste(im, (x, y))
    canvas.save(dest, "JPEG", quality=86, optimize=True, progressive=True)


def share_font(name: str, size: int):
    """Load one of the site's woff2 fonts for Pillow, which can't read woff2 itself."""
    import io
    from fontTools.ttLib import TTFont
    from PIL import ImageFont
    f = TTFont(ROOT / "assets" / "fonts" / name)
    f.flavor = None
    buf = io.BytesIO()
    f.save(buf)
    buf.seek(0)
    return ImageFont.truetype(buf, size)


def article_share_image(issue_out: Path, page_n: int, dest: Path, bg: str, title: str, dek: str, kicker: str):
    """1200×630 social card: the printed page beside the headline, summary and logo."""
    from PIL import Image, ImageDraw
    W, H, pad = 1200, 630, 56
    canvas = Image.new("RGB", (W, H), bg)
    page_img = Image.open(issue_out / "pages" / f"p{page_n:03d}-lg.webp").convert("RGB")
    pw = round(page_img.width * H / page_img.height)
    canvas.paste(page_img.resize((pw, H), Image.LANCZOS), (0, 0))
    d = ImageDraw.Draw(canvas)
    d.line((pw, 0, pw, H), fill="#d9d9d4", width=1)
    x, width = pw + pad, W - pw - 2 * pad
    # Serious Sans has no ellipsis, dashes or middle dot
    plain = lambda t: t.replace("…", "...").replace("—", "-").replace("–", "-")

    def wrap(text, font):
        lines = [""]
        for word in plain(text).split():
            trial = (lines[-1] + " " + word).strip()
            if lines[-1] and d.textlength(trial, font=font) > width:
                lines.append(word)
            else:
                lines[-1] = trial
        return lines

    logo = Image.open(ROOT / "argot-logo.png").convert("RGBA")
    logo = logo.resize((210, round(logo.height * 210 / logo.width)), Image.LANCZOS)
    logo_y = H - pad - logo.height + 10
    for size in range(60, 33, -2):               # largest headline that leaves room for the summary
        big, small = share_font("serious-sans-bold.woff2", size), share_font("serious-sans.woff2", 27)
        head, body = wrap(title, big), wrap(dek, small)
        end = pad + 44 + len(head) * size * 1.12 + 22 + len(body) * 37
        if end < logo_y - 20 and all(d.textlength(l, font=big) <= width for l in head):
            break
    d.text((x, pad), plain(kicker), font=share_font("serious-sans.woff2", 22), fill="#6b6b66")
    y = pad + 44
    for line in head:
        d.text((x, y), line, font=big, fill="#111111")
        y += size * 1.12
    y += 22
    for line in body:
        d.text((x, y), line, font=small, fill="#333333")
        y += 37
    canvas.paste(logo, (x, logo_y), logo)
    canvas.save(dest, "JPEG", quality=88, optimize=True, progressive=True)


# --------------------------------------------------------------------------- text extraction

def extract(issue_no: str):
    """Write a first-draft Markdown file per article from the PDF's text layer.
    Never overwrites an existing file. Drafts need a human edit before launch."""
    src_dir = ISSUES_SRC / issue_no
    issue = load_json(src_dir / "issue.json")
    doc, pages = pdf_pages(src_dir / issue["source_pdf"])
    art_dir = src_dir / "articles"
    art_dir.mkdir(exist_ok=True)
    for a in issue["articles"]:
        dest = art_dir / f"{a['slug']}.md"
        if dest.exists():
            print(f"  skip {dest.name} (exists)")
            continue
        paras = []
        for n in range(a["start_page"], a["end_page"] + 1):
            page, clip = pages[n - 1]
            for b in page.get_text("blocks", clip=clip, sort=True):
                t = re.sub(r"-\n(?=[a-z])", "", b[4])          # re-join hyphenated words
                t = re.sub(r"\s*\n\s*", " ", t).strip()
                if len(t) > 1 and not re.fullmatch(r"\d{1,3}", t):  # drop folios
                    paras.append(t)
        body = "\n\n".join(paras)
        dest.write_text("<!-- DRAFT: auto-extracted from the PDF. Check order, headings, pull quotes "
                        "and captions, then delete this line. -->\n\n" + body + "\n", encoding="utf-8")
        print(f"  wrote {dest.relative_to(ROOT)}")
    doc.close()


# --------------------------------------------------------------------------- site model

def load_site():
    site = load_json(CONTENT / "site.json")
    site["url"] = site["url"].rstrip("/")
    site["year"] = dt.date.today().year
    return site


def load_issues(site, out: Path, render: bool):
    issues = []
    if not ISSUES_SRC.exists():
        return issues
    for d in sorted(p for p in ISSUES_SRC.iterdir() if (p / "issue.json").exists()):
        issue = load_json(d / "issue.json")
        n = issue["number"]
        issue["path"] = f"/issues/{n}/"
        issue["date_human"] = human_date(issue["date"])
        issue.setdefault("subtitle", "")
        issue.setdefault("description", "")
        issue["credits"] = md_to_html(issue["credits"]) if issue.get("credits") else ""
        issue_out = out / "issues" / str(n)
        if render:
            issue["pages"] = render_issue_images(issue, d, issue_out, site["colors"]["background"])
        issue["page_count"] = len(issue.get("pages", []))

        arts = []
        for a in issue["articles"]:
            a = dict(a)
            a.setdefault("kind", "Interview")
            a.setdefault("authors", [])
            a.setdefault("photographers", [])
            a.setdefault("end_page", a["start_page"])
            a["pages_label"] = page_range(page_label(issue, a["start_page"]), page_label(issue, a["end_page"]))
            md_file = d / "articles" / f"{a['slug']}.md"
            a["has_text"] = md_file.exists()
            a["path"] = f"{issue['path']}{a['slug']}/" if a["has_text"] else f"{issue['path']}#p{a['start_page']}"
            a["reader_path"] = f"{issue['path']}#p{a['start_page']}"
            if a["has_text"]:
                raw = md_file.read_text(encoding="utf-8")
                if "<!-- DRAFT" in raw:
                    print(f"  ! {md_file.relative_to(ROOT)} is still marked DRAFT")
                a["body"] = md_to_html(raw)
                a["words"] = len(plain(a["body"]).split())
                a["minutes"] = max(1, round(a["words"] / 230))
            if a.get("dek"):
                a["description"] = a["dek"]
            elif a["has_text"]:
                text = plain(a["body"])
                a["description"] = text if len(text) <= 155 else text[:152].rsplit(" ", 1)[0] + "…"
            else:
                a["description"] = ""
            if a.get("hero_image"):
                src = d / a["hero_image"]
                dst = issue_out / a["slug"] / Path(a["hero_image"]).name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                a["hero_src"] = f"{issue['path']}{a['slug']}/{dst.name}"
            arts.append(a)
        for i, a in enumerate(arts):
            a["prev"] = next((x for x in reversed(arts[:i]) if x["has_text"]), None)
            a["next"] = next((x for x in arts[i + 1:] if x["has_text"]), None)
        issue["articles"] = arts

        # label each page with the article it belongs to (for alt text and the contents panel)
        for p in issue.get("pages", []):
            p["article"] = next((a["title"] for a in arts if a["start_page"] <= p["n"] <= a["end_page"]), None)
            p["label"] = page_label(issue, p["n"])
            p["alt"] = (f"Page {p['label']}" if p["label"].isdigit() else p["label"]) + \
                (f": {p['article']}" if p["article"] else "")
            if p["n"] == 1:
                p["alt"] = f"Cover of The Argot, {issue['title']}"
        issues.append(issue)
    issues.sort(key=lambda i: i["number"], reverse=True)
    return issues


# --------------------------------------------------------------------------- structured data

def ld_org(site):
    org = {
        "@type": "Organization", "@id": f"{site['url']}/#organization",
        "name": site["name"], "url": f"{site['url']}/",
        "logo": {"@type": "ImageObject", "url": f"{site['url']}/argot-logo.png", "width": 1000, "height": 422},
        "description": site["description"],
        "parentOrganization": {"@type": "Organization", "name": site["publisher"]},
    }
    if site.get("email"):
        org["email"] = site["email"]
    if site.get("instagram"):
        org["sameAs"] = [f"https://www.instagram.com/{site['instagram']}/"]
    return org


def ld_website(site):
    return {"@type": "WebSite", "@id": f"{site['url']}/#website", "name": site["name"],
            "url": f"{site['url']}/", "inLanguage": site["language"],
            "publisher": {"@id": f"{site['url']}/#organization"}}


def ld_periodical(site):
    return {"@type": "Periodical", "@id": f"{site['url']}/#periodical", "name": site["name"],
            "url": f"{site['url']}/", "inLanguage": site["language"],
            "publisher": {"@id": f"{site['url']}/#organization"}}


def ld_issue(site, issue):
    return {"@type": "PublicationIssue", "@id": f"{site['url']}{issue['path']}#issue",
            "issueNumber": str(issue["number"]), "name": f"{site['name']}, {issue['title']}",
            "datePublished": issue["date"], "url": f"{site['url']}{issue['path']}",
            "image": f"{site['url']}{issue['path']}cover.jpg",
            "isPartOf": {"@id": f"{site['url']}/#periodical"},
            **({"numberOfPages": issue["page_count"]} if issue.get("page_count") else {}),
            "hasPart": [{"@type": "Article", "headline": a["title"], "url": f"{site['url']}{a['path']}"}
                        for a in issue["articles"] if a["has_text"]]}


def ld_breadcrumbs(site, crumbs):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name, "item": f"{site['url']}{path}"}
        for i, (name, path) in enumerate(crumbs)]}


def ld_article(site, issue, a):
    people = lambda names: [{"@type": "Person", "name": n} for n in names]
    art = {"@type": "Article", "@id": f"{site['url']}{a['path']}#article",
           "headline": a.get("seo_title") or a["title"], "description": a.get("dek", ""),
           "url": f"{site['url']}{a['path']}", "mainEntityOfPage": f"{site['url']}{a['path']}",
           "datePublished": a.get("date", issue["date"]), "inLanguage": site["language"],
           "image": [f"{site['url']}{issue['path']}{a['slug']}/og.jpg"],
           "publisher": {"@id": f"{site['url']}/#organization"},
           "isPartOf": {"@id": f"{site['url']}{issue['path']}#issue"},
           "pageStart": page_label(issue, a["start_page"]), "pageEnd": page_label(issue, a["end_page"]),
           "wordCount": a.get("words")}
    if a["authors"]:
        art["author"] = people(a["authors"])
    else:
        art["author"] = {"@id": f"{site['url']}/#organization"}
    if a.get("subject"):
        art["about"] = {"@type": "Person", "name": a["subject"]}
    return art


def ld(*nodes):
    return json.dumps({"@context": "https://schema.org", "@graph": list(nodes)},
                      ensure_ascii=False, indent=2).replace("</", "<\\/")


# --------------------------------------------------------------------------- build

def build(out: Path, launched: bool):
    site = load_site()
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True, trim_blocks=True, lstrip_blocks=True)
    env.filters["human_date"] = human_date
    out.mkdir(parents=True, exist_ok=True)

    # clean what we own
    for f in GENERATED_FILES:
        (out / f).unlink(missing_ok=True)
    for d in GENERATED_DIRS:
        target = out / d
        if target.exists() and not launched:
            rmtree(target)

    def write(rel: str, text: str):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def page(template, rel, **ctx):
        write(rel, env.get_template(template).render(site=site, launched=launched, **ctx))

    urls = []  # (path, lastmod or None)

    if not launched:
        page("coming_soon.html", "index.html",
             jsonld=ld(ld_website(site), ld_org(site)))
        page("404.html", "404.html", standalone=True)
        urls.append(("/", None))
    else:
        issues = load_issues(site, out, render=True)
        if not issues:
            sys.exit("launched is true but there is no issue in _content/issues/")
        latest = issues[0]
        keep = {str(i["number"]) for i in issues}
        issues_out = out / "issues"
        if issues_out.exists():   # remove issues that no longer exist in _content
            for d in issues_out.iterdir():
                if d.is_dir() and d.name not in keep:
                    rmtree(d)

        page("home.html", "index.html", issue=latest, issues=issues,
             jsonld=ld(ld_website(site), ld_org(site), ld_periodical(site), ld_issue(site, latest)))
        urls.append(("/", latest["date"]))

        about_meta, about_body = front_matter((CONTENT / "about.md").read_text(encoding="utf-8"))
        page("about.html", "about/index.html", meta=about_meta, body=md_to_html(about_body),
             jsonld=ld(ld_org(site), {"@type": "AboutPage", "url": f"{site['url']}/about/",
                                      "name": f"About {site['name']}",
                                      "about": {"@id": f"{site['url']}/#organization"}},
                       ld_breadcrumbs(site, [(site["name"], "/"), ("About", "/about/")])))
        urls.append(("/about/", None))

        page("issues.html", "issues/index.html", issues=issues,
             jsonld=ld(ld_periodical(site), ld_breadcrumbs(site, [(site["name"], "/"), ("Issues", "/issues/")])))
        urls.append(("/issues/", latest["date"]))

        for issue in issues:
            reader_data = {
                "issue": issue["number"],
                "title": issue["title"],
                "base": f"{issue['path']}pages/",
                "firstAlone": issue.get("first_page_alone", True),
                # unprinted pages in the physical copy (e.g. the inside front cover), so spreads pair as printed
                "blankAfter": issue.get("blank_after", []),
                "pages": [{"n": p["n"], "f": p["name"], "w": p["w"], "h": p["h"], "alt": p["alt"], "label": p["label"]}
                          for p in issue["pages"]],
                "articles": [{"title": a["title"], "start": a["start_page"], "end": a["end_page"],
                              "subject": a.get("subject", ""),
                              "url": a["path"] if a["has_text"] else None} for a in issue["articles"]],
                "widths": PAGE_WIDTHS,
            }
            page("issue.html", f"issues/{issue['number']}/index.html", issue=issue,
                 reader_json=json.dumps(reader_data, ensure_ascii=False).replace("</", "<\\/"),
                 jsonld=ld(ld_periodical(site), ld_issue(site, issue),
                           ld_breadcrumbs(site, [(site["name"], "/"), ("Issues", "/issues/"),
                                                 (issue["title"], issue["path"])])))
            urls.append((issue["path"], issue.get("updated", issue["date"])))

            issue_out = out / "issues" / str(issue["number"])
            for a in issue["articles"]:
                if not a["has_text"]:
                    continue
                art_out = issue_out / a["slug"]
                art_out.mkdir(parents=True, exist_ok=True)
                article_share_image(issue_out, a.get("image_page", a["start_page"]), art_out / "og.jpg",
                                    site["colors"]["background"], a.get("seo_title") or a["title"],
                                    a.get("dek", ""), f"{issue['title']} | {a['kind']}")
                page("article.html", f"issues/{issue['number']}/{a['slug']}/index.html",
                     issue=issue, a=a,
                     jsonld=ld(ld_article(site, issue, a),
                               ld_breadcrumbs(site, [(site["name"], "/"), ("Issues", "/issues/"),
                                                     (issue["title"], issue["path"]), (a["title"], a["path"])])))
                urls.append((a["path"], a.get("updated", a.get("date", issue["date"]))))

        page("404.html", "404.html", standalone=False)
        page("feed.xml", "feed.xml", issues=issues,
             updated=max(i.get("updated", i["date"]) for i in issues))

    # site-wide files
    page("sitemap.xml", "sitemap.xml", urls=urls)
    page("robots.txt", "robots.txt")
    write("site.webmanifest", json.dumps({
        "name": site["name"], "short_name": "Argot", "description": site["description"],
        "start_url": "/", "scope": "/", "display": "standalone", "lang": site["language"],
        "background_color": site["colors"]["background"], "theme_color": site["colors"]["background"],
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ]}, indent=2, ensure_ascii=False) + "\n")
    expires = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=360)).strftime("%Y-%m-%dT00:00:00Z")
    write(".well-known/security.txt",
          f"Contact: mailto:{site['email']}\nExpires: {expires}\nPreferred-Languages: en\n"
          f"Canonical: {site['url']}/.well-known/security.txt\n")
    print(f"Built {'launched' if launched else 'coming-soon'} site → {out.relative_to(ROOT) if out != ROOT else 'repo root'}"
          f" ({len(urls)} URLs in sitemap)")


def preview_copy_static(out: Path):
    """_preview/ needs the static files too so it can be served on its own."""
    for name in ["CNAME", "argot-logo.png", "og.png", "favicon.ico", "apple-touch-icon.png",
                 "icon-192.png", "icon-512.png", "icon-maskable-512.png"]:
        shutil.copy2(ROOT / name, out / name)
    if (out / "assets").exists():
        rmtree(out / "assets")
    shutil.copytree(ROOT / "assets", out / "assets")


def main():
    # Windows consoles default to cp1252, which can't print the arrows in our messages.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="build", choices=["build", "extract"])
    ap.add_argument("issue", nargs="?", help="issue number (for extract)")
    ap.add_argument("--preview", action="store_true", help="build the launched site into _preview/")
    ap.add_argument("--serve", action="store_true", help="--preview, then serve on http://localhost:8000")
    args = ap.parse_args()

    if args.command == "extract":
        if not args.issue:
            sys.exit("usage: build.py extract <issue number>")
        extract(args.issue)
        return

    if args.preview or args.serve:
        out = ROOT / "_preview"
        preview_copy_static(out) if out.exists() else (out.mkdir(), preview_copy_static(out))
        build(out, launched=True)
        if args.serve:
            import functools, http.server
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
            print("Serving http://localhost:8000  (Ctrl+C to stop)")
            http.server.ThreadingHTTPServer(("", 8000), handler).serve_forever()
    else:
        build(ROOT, launched=load_site()["launched"])


if __name__ == "__main__":
    main()
