#!/usr/bin/env python3
"""Copy the shared menu (nav.html) into every help page: an include applied before upload.

SharePoint's security policy for uploaded HTML blocks loading the menu in the browser, so each
page carries its own copy of the menu between <!-- menu:start --> and <!-- menu:end -->.
Edit nav.html, run this, then upload the pages again.

Usage: python3 apply_menu.py <folder>      e.g.  python3 apply_menu.py ../MyMITCHelp/site
"""
import re
import sys
from pathlib import Path

MARKERS = re.compile(r"<!-- menu:start -->.*?<!-- menu:end -->", re.S)


def apply(folder: Path) -> int:
    menu = (folder / "nav.html").read_text(encoding="utf-8").strip()
    count = 0
    for page in sorted(folder.glob("*.html")):
        if page.name == "nav.html":
            continue
        text = page.read_text(encoding="utf-8")
        if not MARKERS.search(text):
            print(f"skipped (no menu markers): {page.name}")
            continue
        own = menu.replace(f'href="{page.name}"', f'href="{page.name}" class="current"', 1)
        new = MARKERS.sub(lambda _: f"<!-- menu:start -->{own}<!-- menu:end -->", text, count=1)
        if new != text:
            page.write_text(new, encoding="utf-8")
            count += 1
    return count


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    print(f"menu updated in {apply(folder)} page(s) in {folder}")
