#!/usr/bin/env python3
"""Convert a Help & Manual (frameset) web export into SharePoint-ready page data.

Output (in OUT dir):
  pages/<slug>.json   ordered blocks per page: {"type":"text","html":...} / {"type":"image",...}
  images/             every image the pages use (BMP converted to PNG)
  toc.json            nested table of contents
  report.txt          conversion warnings
  preview/            local HTML preview of the result (open preview/index.html)
  site/               the same HTML pages with their images, ready to upload to a document library

Tokens left in the HTML for the import script to fill in:
  {{PAGEBASE}}  -> server-relative URL of the SitePages folder holding the pages
  {{ASSETBASE}} -> server-relative URL of the Site Assets folder holding the images

Usage: python convert_hm_to_sharepoint.py <help-output-dir> <out-dir> ["Help title"]
  The title appears at the top of the menu and in browser tabs (default: myMITC Help).
  The SharePoint scripts in tools/ are copied into <out-dir> so it is ready to upload.
"""
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup, NavigableString, Tag

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apply_menu  # noqa: E402

SRC = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
TITLE = sys.argv[3] if len(sys.argv) > 3 else "myMITC Help"
INLINE_ICON_MAX = 48          # images this small inside text become bold [alt] text
MAX_IMAGE_WIDTH = 1000         # cap for image web part width
INDENT_STEP = 13               # Help & Manual indents list levels by 13px
# False: SharePoint page (.aspx) output - text web parts cannot hold images, so pictures inside
#        sentences become separate image blocks (large) or bold [name] text (small icons).
# True:  HTML site output - pictures stay inline in the sentence, as in the original help.
HTML_MODE = False


def has_content(h: str) -> bool:
    return bool(re.sub(r"<[^>]+>|\s|\xa0", "", h)) or "<img" in h

warnings: list[str] = []
used_images: dict[str, str] = {}   # source filename (lower) -> output filename


def warn(msg):
    warnings.append(msg)


def read(path: Path) -> BeautifulSoup:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    return BeautifulSoup(text, "lxml")


def slug_for(filename: str) -> str:
    stem = Path(unquote(filename)).stem.lower()
    stem = re.sub(r"[^a-z0-9_-]+", "-", stem).strip("-")
    return stem or "page"


# ---------------------------------------------------------------- TOC
def parse_toc():
    soup = read(SRC / "hmcontent.htm")
    root = soup.find(id="toc")

    def walk(ul):
        items = []
        for li in ul.find_all("li", recursive=False):
            a = li.find("a", recursive=False) or li.find("a")
            if not a or not a.get("href", "").lower().endswith(".htm"):
                continue
            node = {"title": a.get_text(" ", strip=True), "file": a["href"], "children": []}
            sub = li.find("ul", recursive=False)
            if sub:
                node["children"] = walk(sub)
            items.append(node)
        return items

    return walk(root)


def flatten(toc, parent=None, out=None):
    out = [] if out is None else out
    for n in toc:
        out.append((n, parent))
        flatten(n["children"], n, out)
    return out


# ---------------------------------------------------------------- images
def register_image(src: str) -> str | None:
    name = unquote(src.split("?")[0].split("#")[0])
    path = SRC / name
    if not path.is_file():
        # Help & Manual exports are case-inconsistent; try a case-insensitive match
        matches = [p for p in SRC.iterdir() if p.name.lower() == Path(name).name.lower()]
        if not matches:
            warn(f"missing image: {src}")
            return None
        path = matches[0]
    key = path.name.lower()
    if key in used_images:
        return used_images[key]
    stem = re.sub(r"[^a-z0-9_-]+", "-", path.stem.lower()).strip("-") or "img"
    ext = path.suffix.lower()
    out_ext = ".png" if ext == ".bmp" else ext
    out_name = stem + out_ext
    n = 2
    while out_name in used_images.values():
        out_name = f"{stem}-{n}{out_ext}"
        n += 1
    dest = OUT / "images" / out_name
    if ext == ".bmp":
        subprocess.run(["sips", "-s", "format", "png", str(path), "--out", str(dest)],
                       check=True, capture_output=True)
    else:
        shutil.copyfile(path, dest)
    used_images[key] = out_name
    return out_name


# ---------------------------------------------------------------- content cleanup
def style_of(tag: Tag) -> str:
    return (tag.get("style") or "").replace(" ", "").lower()


def is_data_table(table: Tag) -> bool:
    return any("border:solid" in style_of(td) for td in table.find_all("td"))


def preprocess(inner: Tag):
    """Turn Help & Manual layout constructs into plain structure."""
    # Toggle headings drawn as a 2-cell table with an arrow icon -> heading paragraph
    for table in inner.find_all("table"):
        if table.find("img", src=re.compile(r"hmtoggle_", re.I)):
            span = table.find("span", class_=re.compile(r"f_Heading\d"))
            level = re.search(r"f_Heading(\d)", " ".join(span["class"])).group(1) if span else "3"
            p = inner.new_tag("p", attrs={"class": f"p_Heading{level}"})
            p.string = table.get_text(" ", strip=True)
            table.replace_with(p)
    # Toggle links -> plain text; hidden toggle bodies are kept (expanded)
    for a in inner.find_all("a", class_="dropdown-toggle"):
        a.unwrap()
    # Layout tables (no borders) -> unwrap their cells in reading order
    for table in reversed(inner.find_all("table")):
        if is_data_table(table):
            continue
        for cell_tag in table.find_all(["td", "tr", "tbody", "thead"]):
            cell_tag.unwrap()
        table.unwrap()
    # Layout divs -> unwrap
    for div in inner.find_all("div"):
        div.unwrap()


def marker_of(p: Tag):
    """Return (marker_text, depth) if paragraph is a fake list item."""
    first = next((c for c in p.children if not (isinstance(c, NavigableString) and not c.strip())), None)
    if not isinstance(first, Tag) or first.name != "span":
        return None
    st = style_of(first)
    if "display:inline-block" not in st or "margin-left:-" not in st:
        return None
    m = re.search(r"padding-left:(\d+)px", style_of(p))
    pad = int(m.group(1)) if m else INDENT_STEP
    depth = max(1, round(pad / INDENT_STEP))
    marker = first.get_text(strip=True)
    first.decompose()
    return marker, depth


def inline_html(node: Tag) -> str:
    """Serialize inline content keeping only bold/italic/underline/links/line breaks."""
    out = []
    for c in node.children:
        if isinstance(c, NavigableString):
            if c.__class__.__name__ in ("Comment", "Script", "Stylesheet"):
                continue
            out.append(html.escape(str(c), quote=False))
            continue
        if not isinstance(c, Tag) or c.name in ("script", "style"):
            continue
        inner = inline_html(c)
        if c.name == "br":
            out.append("<br>")
        elif c.name == "img":
            alt = (c.get("alt") or "").strip()
            src = c.get("src", "")
            if re.match(r"^(hmtoggle|btn_)", Path(src).name or alt, re.I):
                continue
            if HTML_MODE:
                name = register_image(src)
                if name:
                    w = re.sub(r"\D", "", c.get("width", "") or "")
                    h = re.sub(r"\D", "", c.get("height", "") or "")
                    size = (f' width="{w}"' if w else "") + (f' height="{h}"' if h else "")
                    out.append(f'<img class="inline" src="{{{{ASSETBASE}}}}/{name}" alt="{html.escape(alt)}"{size}>')
                elif alt:   # picture missing from the source: keep its name so the sentence still reads
                    out.append(f"<strong>[{html.escape(alt)}]</strong>")
            elif alt:
                out.append(f"<strong>[{html.escape(alt)}]</strong>")
        elif c.name == "a":
            href = link_target(c.get("href", ""))
            out.append(f'<a href="{html.escape(href)}">{inner}</a>' if href and inner.strip() else inner)
        elif c.name in ("b", "strong"):
            out.append(f"<strong>{inner}</strong>" if inner.strip() else inner)
        elif c.name in ("i", "em"):
            out.append(f"<em>{inner}</em>" if inner.strip() else inner)
        elif c.name == "u":
            out.append(f"<u>{inner}</u>" if inner.strip() else inner)
        else:
            st = style_of(c)
            if inner.strip():
                if "font-weight:bold" in st:
                    inner = f"<strong>{inner}</strong>"
                if "font-style:italic" in st:
                    inner = f"<em>{inner}</em>"
                if "text-decoration:underline" in st and c.name != "a":
                    inner = f"<u>{inner}</u>"
            out.append(inner)
    return "".join(out)


known_slugs: dict[str, str] = {}   # source filename (lower) -> slug
pending_files: list[str] = []      # non-TOC topics discovered through links


def link_target(href: str) -> str:
    href = href.strip()
    if not href or href.lower().startswith(("javascript:", "#")):
        return ""
    if re.match(r"^(https?:|mailto:)", href, re.I):
        if " > " in href or href.startswith("http: "):   # broken links in source
            warn(f"broken external link dropped: {href}")
            return ""
        return href
    target = unquote(href.split("#")[0].split("?")[0])
    low = target.lower()
    if low.endswith(".htm") or low.endswith(".html"):
        if not (SRC / target).is_file():
            warn(f"link to missing topic: {href}")
            return ""
        if low not in known_slugs:
            known_slugs[low] = unique_slug(slug_for(target))
            pending_files.append(target)
        return "{{PAGEBASE}}/" + known_slugs[low] + ".aspx"
    # other local files (pdf, docx...) - point at the assets folder; file is copied
    if (SRC / target).is_file():
        out_name = register_doc(target)
        return "{{ASSETBASE}}/" + out_name
    warn(f"link to missing file: {href}")
    return ""


def register_doc(target: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(target).name)
    dest = OUT / "images" / name
    if not dest.exists():
        shutil.copyfile(SRC / target, dest)
    used_images[target.lower()] = name
    return name


def unique_slug(base: str) -> str:
    slug, n = base, 2
    while slug in known_slugs.values():
        slug = f"{base}-{n}"
        n += 1
    return slug


# ---------------------------------------------------------------- page conversion
class Builder:
    def __init__(self):
        self.blocks = []
        self.buf: list[str] = []
        self.list_stack: list[str] = []   # "ul"/"ol" per open level

    def close_lists(self, to_depth=0):
        while len(self.list_stack) > to_depth:
            self.buf.append(f"</li></{self.list_stack.pop()}>")

    def text(self, s: str):
        self.close_lists()
        self.buf.append(s)

    def list_item(self, kind: str, depth: int, content: str):
        if depth > len(self.list_stack) + 1:
            depth = len(self.list_stack) + 1
        if depth <= len(self.list_stack):
            self.close_lists(depth)
            if self.list_stack[-1] != kind:
                self.buf.append(f"</li></{self.list_stack.pop()}>")
                self.buf.append(f"<{kind}><li>")
                self.list_stack.append(kind)
            else:
                self.buf.append("</li><li>")
        else:
            self.buf.append(f"<{kind}><li>")
            self.list_stack.append(kind)
        self.buf.append(content)

    def flush(self):
        self.close_lists()
        h = "".join(self.buf).strip()
        h = re.sub(r"(<p>(\s|&nbsp;|\xa0)*</p>\s*)+", "", h)
        if h and has_content(h):
            self.blocks.append({"type": "text", "html": h})
        self.buf = []

    def image(self, img: Tag):
        name = register_image(img.get("src", ""))
        if not name:
            return
        self.flush()
        w = int(re.sub(r"\D", "", img.get("width", "") or "0") or 0)
        h = int(re.sub(r"\D", "", img.get("height", "") or "0") or 0)
        if w > MAX_IMAGE_WIDTH and h:
            h = round(h * MAX_IMAGE_WIDTH / w)
            w = MAX_IMAGE_WIDTH
        alt = (img.get("alt") or "").strip()
        self.blocks.append({"type": "image", "file": name, "alt": alt, "width": w, "height": h, "caption": ""})


def big_images(p: Tag):
    res = []
    for img in p.find_all("img"):
        w = int(re.sub(r"\D", "", img.get("width", "") or "0") or 0)
        h = int(re.sub(r"\D", "", img.get("height", "") or "0") or 0)
        if (w > INLINE_ICON_MAX or h > INLINE_ICON_MAX) or (not w and not h):
            res.append(img)
    return res


def convert_paragraph(p: Tag, b: Builder):
    cls = " ".join(p.get("class") or [])
    # Large images: split paragraph around them
    imgs = big_images(p)
    # HTML output keeps pictures inside sentences; only a picture standing alone becomes a figure
    if imgs and HTML_MODE and re.sub(r"\s|\xa0", "", p.get_text()):
        imgs = []
    if imgs:
        for img in imgs:
            img.replace_with(f"\x00IMG{id(img)}\x00")
        segments = re.split(r"\x00IMG(\d+)\x00", str(p))
        lookup = {str(id(i)): i for i in imgs}
        for i, seg in enumerate(segments):
            if i % 2:
                b.image(lookup[seg])
            else:
                frag = BeautifulSoup(seg, "lxml")
                text = inline_html(frag.body or frag).strip()
                typed = re.match(r"^((?:<[^>]+>)*)\s*([•▪])\s*", text)
                if typed:
                    b.list_item("ul", 1 if typed.group(2) == "•" else 2, typed.group(1) + text[typed.end():])
                elif has_content(text):
                    b.text(f"<p>{text}</p>")
        return

    if "p_ImageCaption" in cls:
        cap = p.get_text(" ", strip=True)
        if cap and b.blocks and b.blocks[-1]["type"] == "image" and not b.buf:
            b.blocks[-1]["caption"] = cap
        elif cap:
            b.text(f"<p><em>{inline_html(p)}</em></p>")
        return

    m = re.search(r"p_Heading(\d)", cls)
    if m:
        text = inline_html(p).strip()
        text = re.sub(r"</?strong>", "", text)
        if re.sub(r"<[^>]+>|\s|\xa0", "", text):
            level = min(4, max(2, int(m.group(1)) if m.group(1) != "1" else 2))
            b.text(f"<h{level}>{text}</h{level}>")
        return

    mk = marker_of(p)
    if mk:
        marker, depth = mk
        kind = "ol" if re.match(r"^([0-9]+|[a-zA-Z]|[ivxIVX]+)[.)]$", marker) else "ul"
        b.list_item(kind, depth, inline_html(p).strip())
        return

    text = inline_html(p).strip()
    typed = re.match(r"^((?:<[^>]+>)*)\s*([•▪])\s*", text)
    if typed:   # bullet typed as a character instead of a list marker
        b.list_item("ul", 1 if typed.group(2) == "•" else 2, typed.group(1) + text[typed.end():])
        return
    if "p_CodeExample" in cls:
        b.text(f"<pre>{text}</pre>")
    elif has_content(text):
        b.text(f"<p>{text}</p>")


def convert_table(t: Tag, b: Builder):
    rows = []
    for tr in t.find_all("tr"):
        cells = []
        for td in tr.find_all(["td", "th"], recursive=False):
            for img in td.find_all("img"):
                w = int(re.sub(r"\D", "", img.get("width", "") or "0") or 0)
                if w > INLINE_ICON_MAX and not HTML_MODE:
                    warn(f"image inside table cell shown as text: {img.get('src')}")
            parts = []
            for p in td.find_all(["p"]) or [td]:
                mk = marker_of(p) if p.name == "p" else None
                txt = inline_html(p).strip()
                if txt:
                    parts.append(("&bull; " if mk else "") + txt)
            span = f' colspan="{td["colspan"]}"' if td.get("colspan") else ""
            cells.append(f"<td{span}>{'<br>'.join(parts)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    b.text("<table><tbody>" + "".join(rows) + "</tbody></table>")


def convert_topic(file: str, title_hint: str):
    soup = read(SRC / file)
    head_title = soup.find("h1", class_="p_Heading1")
    title = head_title.get_text(" ", strip=True) if head_title else (soup.title.get_text(strip=True) if soup.title else title_hint)
    inner = soup.find(id="innerdiv") or soup.find(id="idcontent")
    if inner is None:
        warn(f"{file}: no content area found")
        return title_hint or title, []
    for t in inner.find_all(["script", "style"]):
        t.decompose()
    preprocess(inner)
    b = Builder()
    for el in inner.find_all(["p", "table", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "img"], recursive=False):
        if el.name == "table":
            convert_table(el, b)
        elif el.name in ("ul", "ol"):
            b.text(f"<{el.name}>" + "".join(f"<li>{inline_html(li)}</li>" for li in el.find_all("li")) + f"</{el.name}>")
        elif el.name == "img":
            b.image(el)
        elif el.name.startswith("h"):
            lvl = min(4, max(2, int(el.name[1])))
            b.text(f"<h{lvl}>{inline_html(el)}</h{lvl}>")
        else:
            convert_paragraph(el, b)
    # stray text directly in innerdiv
    b.flush()
    return title_hint or title, b.blocks


def main():
    if OUT.exists():
        for sub in ("pages", "images", "preview", "site"):
            shutil.rmtree(OUT / sub, ignore_errors=True)
    for sub in ("pages", "images", "preview"):
        (OUT / sub).mkdir(parents=True, exist_ok=True)

    toc = parse_toc()
    flat = flatten(toc)
    seen = set()
    for node, _ in flat:
        low = node["file"].lower()
        if low not in known_slugs:
            known_slugs[low] = unique_slug(slug_for(node["file"]))
        node["slug"] = known_slugs[low]
        if low in seen:
            warn(f"topic appears more than once in TOC: {node['file']} ({node['title']})")
        seen.add(low)

    pages = {}
    queue = [(n["file"], n["title"]) for n, _ in flat]
    done = set()
    while queue:
        file, title = queue.pop(0)
        low = file.lower()
        if low in done:
            continue
        done.add(low)
        t, blocks = convert_topic(file, title)
        slug = known_slugs[low]
        pages[slug] = {"slug": slug, "title": t, "source": file, "blocks": blocks}
        while pending_files:
            f = pending_files.pop(0)
            if f.lower() not in done:
                queue.append((f, ""))

    in_toc = {n["slug"] for n, _ in flat}
    extra = sorted(set(pages) - in_toc)
    if extra:
        toc.append({"title": "Other topics", "file": None, "slug": None,
                    "children": [{"title": pages[s]["title"], "file": pages[s]["source"], "slug": s, "children": []} for s in extra]})

    for slug, page in pages.items():
        (OUT / "pages" / f"{slug}.json").write_text(json.dumps(page, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "toc.json").write_text(json.dumps(toc, ensure_ascii=False, indent=1), encoding="utf-8")

    # Second pass for the HTML output, with pictures kept inline
    global HTML_MODE
    HTML_MODE = True
    html_pages = {}
    for slug, page in pages.items():
        _, blocks = convert_topic(page["source"], page["title"])
        html_pages[slug] = {**page, "blocks": blocks}
    HTML_MODE = False
    pages_for_site = html_pages

    write_html_site(toc, pages_for_site, OUT / "preview", "../images/", TITLE)
    # Uploadable static site: pages + images side by side (see Upload-MyMITCHelpHtml.ps1)
    write_html_site(toc, pages_for_site, OUT / "site", "images/", TITLE)
    shutil.copytree(OUT / "images", OUT / "site" / "images")

    n_img = sum(1 for p in pages.values() for b in p["blocks"] if b["type"] == "image")
    empty = [s for s, p in pages.items() if not p["blocks"]]
    summary = [f"pages: {len(pages)} ({len(in_toc)} in TOC, {len(extra)} linked but not in TOC)",
               f"image blocks: {n_img}", f"files copied to images/: {len(set(used_images.values()))}",
               f"empty pages: {len(empty)} {empty}", f"warnings: {len(warnings)}"]
    (OUT / "report.txt").write_text("\n".join(summary + [""] + sorted(set(warnings))) + "\n", encoding="utf-8")
    print("\n".join(summary))

    # Put the SharePoint scripts next to the output, so the folder is ready to upload
    for script in ("Upload-MyMITCHelpHtml.ps1", "Import-MyMITCHelp.ps1"):
        if (Path(__file__).parent / script).is_file():
            shutil.copyfile(Path(__file__).parent / script, OUT / script)


SITE_CSS = """
body{font-family:'Segoe UI',Arial,sans-serif;margin:0;display:flex;color:#222;background:#fff}
nav{width:300px;flex:none;height:100vh;overflow:auto;border-right:1px solid #ddd;padding:8px 8px 40px;font-size:13px;position:sticky;top:0;box-sizing:border-box;background:#fafafa}
nav .navtitle{font-weight:600;font-size:15px;margin:6px 4px 10px}
nav ul{padding-left:14px;margin:0}nav li{margin:3px 0}
nav a{color:#1f4e79;text-decoration:none}nav a:hover{text-decoration:underline}
nav a.current{font-weight:700;color:#000;background:#e3ecf7;padding:1px 3px;border-radius:3px}
main{max-width:1000px;padding:16px 32px 60px;min-width:0}
h1{font-size:26px;margin-top:8px}h2{font-size:20px;margin-top:28px}h3{font-size:17px}h4{font-size:15px}
table{border-collapse:collapse;margin:10px 0}td{border:1px solid #999;padding:4px 8px;vertical-align:top}
figure{margin:12px 0}figcaption{font-size:12px;color:#555}
img{max-width:100%;height:auto;border:1px solid #eee}
img.inline{border:none;vertical-align:middle;margin:0 2px}
@media print{nav{display:none}main{max-width:none;padding:0}}
"""


def write_html_site(toc, pages, dest: Path, img_prefix: str, nav_title: str = "myMITC Help"):
    """Static HTML help: one page per topic with the TOC as a sidebar."""
    dest.mkdir(parents=True, exist_ok=True)
    page_link = re.compile(r"\{\{PAGEBASE\}\}/([^\"#]+)\.aspx")

    def nav(nodes, current):
        items = []
        for n in nodes:
            if n.get("slug"):
                cls = ' class="current"' if n["slug"] == current else ""
                link = f'<a href="{n["slug"]}.html"{cls}>{html.escape(n["title"])}</a>'
            else:
                link = html.escape(n["title"])
            items.append(f"<li>{link}{nav(n['children'], current) if n['children'] else ''}</li>")
        return "<ul>" + "".join(items) + "</ul>"

    def render(page):
        parts = [f"<h1>{html.escape(page['title'])}</h1>"]
        for blk in page["blocks"]:
            if blk["type"] == "text":
                h = page_link.sub(lambda m: m.group(1) + ".html", blk["html"])
                parts.append(h.replace("{{ASSETBASE}}/", img_prefix))
            else:
                cap = f"<figcaption>{html.escape(blk['caption'])}</figcaption>" if blk["caption"] else ""
                wattr = f' width="{blk["width"]}"' if blk["width"] else ""
                parts.append(f'<figure><img src="{img_prefix}{blk["file"]}" alt="{html.escape(blk["alt"])}"{wattr} loading="lazy">{cap}</figure>')
        return "".join(parts)

    # The menu is kept in one file, nav.html, and copied into every page between markers
    # (apply_menu.py). SharePoint's security policy for uploaded HTML blocks loading it in the
    # browser, so the pages contain no scripts at all.
    def doc(title, current, body):
        return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
                f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>{html.escape(title)} - {html.escape(nav_title)}</title><style>{SITE_CSS}</style></head>"
                f"<body><nav><div class='navtitle'><a href='index.html'>{html.escape(nav_title)}</a></div>"
                f"<div id='toc'><!-- menu:start --><!-- menu:end --></div></nav>"
                f"<main>{body}</main></body></html>")

    (dest / "nav.html").write_text(nav(toc, None), encoding="utf-8")

    for slug, page in pages.items():
        (dest / f"{slug}.html").write_text(doc(page["title"], slug, render(page)), encoding="utf-8")
    contents = f"<h1>{html.escape(nav_title)}</h1><h2>Contents</h2>{nav(toc, None)}"
    (dest / "index.html").write_text(doc("Contents", None, contents), encoding="utf-8")
    apply_menu.apply(dest)


if __name__ == "__main__":
    main()
