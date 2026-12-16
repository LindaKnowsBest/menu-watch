"""
menu-watch: checks restaurant menu pages and records what changed.

Run it with:   python fetch.py

For every restaurant in restaurants.json it:
  1. downloads the menu page,
  2. keeps only the readable text, one line per dish, heading, price...,
  3. compares it with the text saved last time in menus/<name>.txt,
  4. if lines were added or removed, saves the new text and adds the change
     to docs/data.json, which the website (docs/index.html) shows.

For PDF menus it notices when the PDF file is replaced, and reads the dishes
with the pdftotext program (it comes with Git for Windows; on Linux it is in
the poppler-utils package).

Apart from pdftotext it only uses Python's standard library, so there is
nothing to install.
"""

import difflib
import hashlib
import http.client
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
RESTAURANTS_FILE = ROOT / "restaurants.json"
MENUS_DIR = ROOT / "menus"
DATA_FILE = ROOT / "docs" / "data.json"

# How the script introduces itself to websites.
BOT_NAME = "menu-watch"
USER_AGENT = f"Mozilla/5.0 (compatible; {BOT_NAME}/1.0; personal menu change checker)"
TIMEOUT_SECONDS = 30

# How many changes the website keeps (newest first).
MAX_CHANGES_KEPT = 300

# If a page suddenly has far fewer lines than last time, it is probably an
# error page or a "we are on holiday" page, not a real menu change.
SHRINK_LIMIT = 0.3

# Text inside these HTML tags is never part of the menu.
SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "title",
             "nav", "footer", "button", "select"}

# These HTML tags start a new line of text.
LINE_TAGS = {"address", "article", "aside", "blockquote", "br", "caption",
             "dd", "div", "dl", "dt", "figcaption", "figure", "h1", "h2",
             "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "ol", "p",
             "pre", "section", "table", "tbody", "tfoot", "thead", "tr", "ul"}

# Table cells stay on the same line, so "Soup | 6.50 €" stays together.
CELL_TAGS = {"td", "th"}


class PageProblem(Exception):
    """Something is wrong with a page. The message is shown on the website."""


# ---------------------------------------------------------------- reading pages

class PageText(HTMLParser):
    """Collects the visible text of an HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        elif tag in LINE_TAGS:
            self.parts.append("\n")
        elif tag in CELL_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag in LINE_TAGS:
            self.parts.append("\n")
        elif tag in CELL_TAGS:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.skip_depth == 0:
            self.parts.append(data)


def html_to_lines(html):
    """Turns an HTML page into a list of clean text lines."""
    parser = PageText()
    parser.feed(html)
    parser.close()
    lines = []
    for raw_line in "".join(parser.parts).split("\n"):
        line = " ".join(raw_line.split())  # squeeze spaces, tabs, &nbsp;
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    return lines


def cut_section(lines, start_text, end_text):
    """Keeps only the part of the page from start_text up to end_text."""
    if start_text:
        wanted = start_text.lower()
        # A line that is exactly start_text (like a heading) wins over a
        # sentence that only mentions it.
        exact = [i for i, line in enumerate(lines) if line.lower() == wanted]
        inside = [i for i, line in enumerate(lines) if wanted in line.lower()]
        if not inside:
            raise PageProblem(f'Could not find the start_text "{start_text}" on the page.')
        lines = lines[(exact or inside)[0]:]
    if end_text:
        for i, line in enumerate(lines[1:], start=1):
            if end_text.lower() in line.lower():
                lines = lines[:i]
                break
        else:
            raise PageProblem(f'Could not find the end_text "{end_text}" on the page.')
    return lines


# ------------------------------------------------------------ downloading pages

@dataclass
class Download:
    url: str           # the address, after any redirects
    content_type: str  # e.g. "text/html" or "application/pdf"
    charset: str       # how the text is encoded, e.g. "utf-8"
    body: bytes        # the file itself

    def is_pdf(self):
        return self.content_type == "application/pdf" or self.body.startswith(b"%PDF-")

    def text(self):
        try:
            return self.body.decode(self.charset, errors="replace")
        except LookupError:  # the site named a character set Python doesn't know
            return self.body.decode("utf-8", errors="replace")


def download(url):
    """Downloads a web page or file."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return Download(
                url=response.geturl(),
                content_type=response.headers.get_content_type(),
                charset=response.headers.get_content_charset() or "utf-8",
                body=response.read(),
            )
    except urllib.error.HTTPError as error:
        raise PageProblem(f"The site answered with error {error.code} ({error.reason}).")
    except urllib.error.URLError as error:
        raise PageProblem(f"Could not reach the site: {error.reason}")
    except (OSError, http.client.HTTPException) as error:
        raise PageProblem(f"Could not download the page: {error}")
    except ValueError:
        raise PageProblem("The link does not look like a web address.")


_robots_rules = {}


def robots_allows(url):
    """Checks the site's robots.txt, the file where sites say what bots may read."""
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    if robots_url not in _robots_rules:
        rules = urllib.robotparser.RobotFileParser()
        try:
            rules.parse(download(robots_url).text().splitlines())
        except PageProblem:
            rules.allow_all = True  # no robots.txt means everything is allowed
        _robots_rules[robots_url] = rules
    return _robots_rules[robots_url].can_fetch(BOT_NAME, url)


def download_allowed(url):
    """Downloads a page, but only if the site's robots.txt allows it."""
    if not robots_allows(url):
        raise PageProblem("This site's robots.txt asks bots not to read this page, so it is skipped.")
    return download(url)


# ------------------------------------------------------------------ PDF menus

class LinkFinder(HTMLParser):
    """Collects the links on a page, with the words that describe each one."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []  # (address, [words]) pairs
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.current = []
            self.links.append((attrs.get("href") or "", self.current))
            self.add_words(attrs.get("aria-label"), attrs.get("title"))
        elif tag == "img" and self.current is not None:
            self.add_words(attrs.get("alt"))

    def handle_endtag(self, tag):
        if tag == "a":
            self.current = None

    def handle_data(self, data):
        if self.current is not None:
            self.add_words(data)

    def add_words(self, *texts):
        for text in texts:
            text = " ".join((text or "").split())
            if text and text not in self.current:
                self.current.append(text)


def file_name_in(url):
    """'https://site.lt/files/Meniu%20LT.pdf' -> 'Meniu LT.pdf'"""
    return unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])


def find_pdf_link(page, pdf_link):
    """Finds the PDF link on a page whose file name or words contain pdf_link."""
    finder = LinkFinder()
    finder.feed(page.text())
    finder.close()
    wanted = pdf_link.lower()
    for href, words in finder.links:
        address = urljoin(page.url, href.strip())
        name = file_name_in(address)
        if name.lower().endswith(".pdf") and (wanted in name.lower() or wanted in " ".join(words).lower()):
            # Some sites give files random names; their own label is nicer then.
            labels = [word for word in words if ".pdf" in word.lower()]
            return address, labels[0] if labels else name
    raise PageProblem(f'Could not find a PDF link with "{pdf_link}" on the page.')


def find_pdftotext():
    """Finds the pdftotext program, which reads the text out of PDF files."""
    found = shutil.which("pdftotext")
    if found:
        return found
    # Git for Windows comes with a copy, but doesn't put it on the PATH.
    for folder in (r"C:\Program Files\Git", r"C:\Program Files (x86)\Git"):
        path = Path(folder) / "mingw64" / "bin" / "pdftotext.exe"
        if path.exists():
            return str(path)
    raise PageProblem("Can't read PDF menus: the pdftotext program was not found.")


def pdf_to_lines(body, columns=False):
    """Reads the text of a PDF menu, one line per dish, heading, price...

    columns=True is for menus printed in two columns side by side: it keeps
    the page layout and splits each line where there is a wide gap.
    """
    with tempfile.TemporaryDirectory() as folder:
        pdf_path = Path(folder) / "menu.pdf"
        pdf_path.write_bytes(body)
        command = [find_pdftotext()] + (["-layout"] if columns else []) + ["-enc", "UTF-8", str(pdf_path), "-"]
        result = subprocess.run(command, capture_output=True, timeout=60)
    lines = []
    for raw_line in result.stdout.decode("utf-8", errors="replace").splitlines():
        for piece in re.split(r"\s{3,}", raw_line.strip()) if columns else [raw_line]:
            line = " ".join(piece.split())
            if line and (not lines or lines[-1] != line):
                lines.append(line)
    return lines


def read_menu_file(menu_file):
    """Returns (menu lines, PDF fingerprint) saved last time. Both empty if none."""
    if not menu_file.exists():
        return [], None
    lines = menu_file.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith("PDF menu"):
        return lines, None
    # PDF menus start with a few lines about the file, then an empty line.
    header = lines[:lines.index("")] if "" in lines else lines
    fingerprint = next((h.removeprefix("Fingerprint: ") for h in header if h.startswith("Fingerprint: ")), None)
    return lines[len(header) + 1:], fingerprint


def check_pdf(restaurant, menu_file, pdf, address, label):
    """Checks a PDF menu: has the file been replaced, and what's new in it?"""
    fingerprint = hashlib.sha256(pdf.body).hexdigest()
    old_lines, old_fingerprint = read_menu_file(menu_file)
    same_file = fingerprint == old_fingerprint
    # Only the file is compared, not its text, because different versions of
    # pdftotext can read the same file slightly differently.
    if same_file and old_lines:
        return None

    lines = cut_section(pdf_to_lines(pdf.body, restaurant.get("pdf_columns", False)),
                        restaurant.get("start_text", ""),
                        restaurant.get("end_text", ""))
    if len(lines) < 3:
        lines = []  # a PDF of pictures: we can only tell when it's replaced
    if same_file and not lines:
        return None
    save_lines(menu_file, [f"PDF menu: {label}", f"Address: {address}",
                           f"Fingerprint: {fingerprint}", ""] + lines)

    change = {"pdf_url": address, "file": label}
    if old_fingerprint is None or same_file:  # the first time we read this menu
        change.update(type="new" if lines else "pdf_new", line_count=len(lines))
    elif lines and old_lines:
        parts = compare(old_lines, lines)
        change.update(type="changed", parts=parts,
                      added_count=sum(len(part["added"]) for part in parts),
                      removed_count=sum(len(part["removed"]) for part in parts))
    else:
        change["type"] = "pdf_changed"
    return change


# --------------------------------------------------------------- comparing menus

def compare(old_lines, new_lines):
    """Finds the parts of the menu that changed.

    Each part has the removed lines, the added lines, and the line just before
    the change ("after"), so a new price can be shown next to its dish.
    """
    parts = []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for operation, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if operation == "equal":
            continue
        parts.append({
            "after": new_lines[new_start - 1] if new_start > 0 else "",
            "removed": old_lines[old_start:old_end],
            "added": new_lines[new_start:new_end],
        })
    return parts


def file_name_for(name):
    """'Senoji Trobelė' -> 'senoji-trobele.txt', "Gaspar's" -> 'gaspars.txt'"""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    plain = re.sub(r"['’]", "", plain)
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return (slug or "restaurant") + ".txt"


def save_lines(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def check(restaurant):
    """Checks one restaurant. Returns the change it found, or None."""
    url = restaurant["url"]
    menu_file = MENUS_DIR / file_name_for(restaurant["name"])
    page = download_allowed(url)

    # The menu is a PDF file linked from this page.
    pdf_link = restaurant.get("pdf_link", "")
    if pdf_link and not page.is_pdf():
        pdf_url, label = find_pdf_link(page, pdf_link)
        pdf = download_allowed(pdf_url)
        if not pdf.is_pdf():
            raise PageProblem(f'The link "{label}" is not a PDF file.')
        return check_pdf(restaurant, menu_file, pdf, pdf_url, label)

    # The address itself is a PDF file.
    if page.is_pdf():
        return check_pdf(restaurant, menu_file, page, url, file_name_in(page.url))

    if page.content_type.startswith("image/"):
        raise PageProblem("This link is a picture, not a web page.")

    lines = html_to_lines(page.text())
    lines = cut_section(lines, restaurant.get("start_text", ""), restaurant.get("end_text", ""))
    if len(lines) < 3:
        raise PageProblem("Found almost no text on the page. The menu may be a picture "
                          "or loaded by JavaScript, which this checker can't read.")

    if not menu_file.exists():
        save_lines(menu_file, lines)
        return {"type": "new", "line_count": len(lines)}

    old_lines = menu_file.read_text(encoding="utf-8").splitlines()
    if len(old_lines) >= 10 and len(lines) < len(old_lines) * SHRINK_LIMIT:
        raise PageProblem(f"The page now has {len(lines)} lines instead of {len(old_lines)}. "
                          "It may be an error page, so it was not saved.")

    parts = compare(old_lines, lines)
    if not parts:
        return None
    save_lines(menu_file, lines)
    return {
        "type": "changed",
        "added_count": sum(len(part["added"]) for part in parts),
        "removed_count": sum(len(part["removed"]) for part in parts),
        "parts": parts,
    }


# ------------------------------------------------------------------- main part

def load_restaurants():
    try:
        restaurants = json.loads(RESTAURANTS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        sys.exit(f"restaurants.json has a mistake on line {error.lineno}: {error.msg}. "
                 "Look for a missing comma, quote or bracket.")
    for number, restaurant in enumerate(restaurants, start=1):
        if not restaurant.get("name") or not restaurant.get("url"):
            sys.exit(f'Restaurant number {number} in restaurants.json needs a "name" and a "url".')
    return restaurants


def load_data():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {}


def main():
    sys.stdout.reconfigure(errors="replace")  # don't crash on unusual letters
    restaurants = load_restaurants()
    data = load_data()
    previous = {r["name"]: r for r in data.get("restaurants", [])}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    MENUS_DIR.mkdir(exist_ok=True)

    statuses = []
    new_changes = []
    print(f"Checking {len(restaurants)} restaurant(s)...")
    for restaurant in restaurants:
        name, url = restaurant["name"], restaurant["url"]
        status = {
            "name": name,
            "city": restaurant.get("city", ""),
            "url": url,
            "state": "ok",
            "message": "",
            "last_changed": previous.get(name, {}).get("last_changed"),
        }
        try:
            if restaurant.get("skip"):
                status.update(state="skipped", message=restaurant["skip"])
                print(f"  {name}: skipped ({restaurant['skip']})")
            elif urlsplit(url).hostname in ("example.com", "www.example.com"):
                status.update(state="example",
                              message="Example entry. Replace it with a real restaurant's menu link.")
                print(f"  {name}: example entry, skipped")
            else:
                change = check(restaurant)
                if change is None:
                    print(f"  {name}: no change")
                else:
                    new_changes.append({"time": now, "restaurant": name, "url": url, **change})
                    status["last_changed"] = now
                    if change["type"] == "new":
                        print(f"  {name}: first check, saved {change['line_count']} lines")
                    elif change["type"] == "pdf_new":
                        print(f"  {name}: first check, PDF menu {change['file']}")
                    elif change["type"] == "pdf_changed":
                        print(f"  {name}: the PDF menu was replaced ({change['file']})")
                    else:
                        print(f"  {name}: {change['added_count']} line(s) added, "
                              f"{change['removed_count']} removed")
        except PageProblem as problem:
            status.update(state="problem", message=str(problem))
            print(f"  {name}: PROBLEM - {problem}")
        # The last saved menu, so the website can show the dishes.
        status["menu"] = read_menu_file(MENUS_DIR / file_name_for(name))[0]
        statuses.append(status)

    data["last_run"] = now
    data["restaurants"] = statuses
    data["changes"] = (new_changes + data.get("changes", []))[:MAX_CHANGES_KEPT]
    DATA_FILE.parent.mkdir(exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8", newline="\n")
    print(f"Done. {len(new_changes)} change(s) saved to docs/data.json")


if __name__ == "__main__":
    main()
