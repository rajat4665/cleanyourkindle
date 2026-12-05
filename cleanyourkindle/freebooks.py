"""Free, legal, DRM-free ebooks from Project Gutenberg (public domain), via the Gutendex API.

`ckindle free-books`                  the most downloaded classics
`ckindle free-books "sherlock"`       search by title or author
On the Kindle itself KOReader can also browse Project Gutenberg, Standard Ebooks, ManyBooks and
the Internet Archive: Search (magnifier) > OPDS catalog, with Wi-Fi on.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

from . import device
from .device import Transport

API = "https://gutendex.com/books/"
UA = {"User-Agent": "cleanyourkindle"}
FOLDER = "documents/Free Books"


def _get(url: str, timeout: int = 60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def search(query: str | None, count: int, language: str = "en") -> list[dict]:
    """Books with an EPUB, most downloaded first."""
    q = {"languages": language}
    if query:
        q["search"] = query
    url = f"{API}?{urllib.parse.urlencode(q)}"
    out: list[dict] = []
    while url and len(out) < count:
        data = json.loads(_get(url, 30))
        for b in data.get("results", []):
            epub = next((v for k, v in b.get("formats", {}).items() if k.startswith("application/epub")), None)
            if epub and not b.get("copyright"):
                out.append({"id": b["id"], "title": b["title"], "epub": epub,
                            "author": "; ".join(a["name"] for a in b.get("authors", [])) or "Unknown"})
        url = data.get("next")
    return out[:count]


def filename(b: dict) -> str:
    author = b["author"].split(";")[0].split(",")[0].strip()
    name = f"{b['title'].split(':')[0].strip()} - {author}"
    return re.sub(r'[\\/:*?"<>|\r\n]+', " ", name)[:120].strip() + ".epub"


def add(t: Transport | None, query: str | None, count: int = 10, language: str = "en",
        dry_run: bool = False) -> list[str]:
    books = search(query, count, language)
    if not books:
        raise RuntimeError(f"No free books found for {query!r}.")
    cache = device.home() / "freebooks"
    cache.mkdir(parents=True, exist_ok=True)
    sent = []
    for b in books:
        name = filename(b)
        print(f"  {b['title'][:60]}  ({b['author'][:30]})")
        if dry_run:
            continue
        local = cache / f"pg{b['id']}.epub"
        if not local.exists():
            local.write_bytes(_get(b["epub"]))
        if t:
            t.put(local, f"{FOLDER}/{name}")
        sent.append(name)
    if t and sent:
        print(f"  {len(sent)} book(s) in '{FOLDER.split('/', 1)[1]}' on the Kindle.")
    return sent
