"""HTML -> normalized article.

The help center is Freshdesk-backed. Observed structure (verified against
live pages on 2026-12-14):

  * articles  -> /support/solutions/articles/<id>-<slug>
                 body lives in <div class="article-body">, title in <h1>
  * folders   -> /support/solutions/folders/<id>   (listing pages)
  * categories-> /support/solutions/<id>           (listing pages)

Screenshots sit inside .article-body, mostly on
s3.amazonaws.com/cdn.freshdesk.com, frequently with empty alt text — so
we keep the nearest heading/paragraph as context for later vision
describing (Step 1.5 of the guide).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from bs4 import BeautifulSoup, Tag

# Decorative assets that never carry product knowledge.
_SKIP_IMG_PATTERNS = (
    "countdownmail.com",
    "/wp-content/uploads/2019/12/Cyber-Monday",
    "brilliantdirectories-logo",
    "marketplacebannertest",
    ".svg",
)
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_TITLE_SUFFIX_RE = re.compile(
    r"\s*\|\s*Brilliant Directories Documentation.*$", re.I
)


@dataclass
class ImageRef:
    url: str
    alt: str = ""
    heading: str = ""
    context: str = ""  # nearby text — used as fallback when vision is off

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "alt": self.alt,
            "heading": self.heading,
            "context": self.context,
        }


@dataclass
class Section:
    heading: str
    level: int
    text: str
    images: list[ImageRef] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "heading": self.heading,
            "level": self.level,
            "text": self.text,
            "images": [i.to_dict() for i in self.images],
        }


@dataclass
class ParsedArticle:
    url: str
    kind: str
    title: str
    sections: list[Section]
    text: str
    content_hash: str
    breadcrumb: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "kind": self.kind,
            "title": self.title,
            "breadcrumb": self.breadcrumb,
            "sections": [s.to_dict() for s in self.sections],
            "text": self.text,
            "content_hash": self.content_hash,
        }

    @property
    def all_images(self) -> list[ImageRef]:
        return [img for s in self.sections for img in s.images]


def _clean_text(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _is_decorative(src: str) -> bool:
    low = src.lower()
    return any(pat.lower() in low for pat in _SKIP_IMG_PATTERNS)


def _resolve_src(src: str, base: str) -> str:
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("http"):
        return src
    if src.startswith("/"):
        m = re.match(r"(https?://[^/]+)", base)
        return (m.group(1) if m else "") + src
    return src


def _pick_body(soup: BeautifulSoup) -> Tag | None:
    for sel in (".article-body", "article", "[role=main]", "main", "#content", ".content"):
        el = soup.select_one(sel)
        if el and len(el.get_text(" ", strip=True)) > 200:
            return el
    # Last resort: the largest <div>.
    divs = soup.find_all("div")
    if not divs:
        return None
    return max(divs, key=lambda d: len(d.get_text(" ", strip=True)))


def _extract_breadcrumb(soup: BeautifulSoup) -> str:
    for sel in (".breadcrumb", ".breadcrumbs", "[aria-label='breadcrumb']"):
        el = soup.select_one(sel)
        if el:
            parts = [p.get_text(" ", strip=True) for p in el.find_all("a")]
            if parts:
                return " » ".join(parts)
    return ""


def parse_article_html(url: str, html: str) -> ParsedArticle:
    soup = BeautifulSoup(html, "lxml")

    # Remove chrome that pollutes retrieval.
    for sel in ("script", "style", "nav", "footer", "header", "noscript"):
        for el in soup.select(sel):
            el.decompose()

    title = ""
    if soup.find("h1"):
        title = _clean_text(soup.find("h1").get_text(" ", strip=True))
    if not title and soup.title:
        title = _TITLE_SUFFIX_RE.sub("", soup.title.string or "").strip()
    if not title:
        title = url.rsplit("/", 1)[-1]

    body = _pick_body(soup)
    sections: list[Section] = []
    if body is None:
        text = _clean_text(soup.get_text(" ", strip=True))
        sections = [Section(heading=title, level=1, text=text)]
    else:
        current = Section(heading=title, level=1, text="")
        last_heading = title
        last_para = ""
        for child in body.descendants:
            if not isinstance(child, Tag):
                continue
            if child.name in ("h1", "h2", "h3", "h4", "h5"):
                if current.text.strip() or current.images:
                    sections.append(current)
                heading = _clean_text(child.get_text(" ", strip=True))
                if heading:
                    last_heading = heading
                current = Section(
                    heading=heading or last_heading,
                    level=int(child.name[1]),
                    text="",
                )
                continue
            if child.name == "img":
                src = child.get("src") or ""
                if not src or _is_decorative(src):
                    continue
                ref = ImageRef(
                    url=_resolve_src(src, url),
                    alt=_clean_text(child.get("alt") or ""),
                    heading=last_heading,
                    context=last_para[:300],
                )
                current.images.append(ref)
                continue
            if child.name in ("p", "li", "td", "th", "figcaption", "pre"):
                # Skip nested duplicates: get_text on the container would
                # re-emit children already captured as p/li.
                if child.name in ("p", "li", "pre") and child.find_parent(
                    ["p", "li", "pre"]
                ):
                    continue
                txt = _clean_text(child.get_text(" ", strip=True))
                if not txt:
                    continue
                prefix = "- " if child.name == "li" else ""
                current.text = (current.text + "\n" + prefix + txt).strip()
                last_para = txt
                continue
            if child.name in ("table",):
                rows = []
                for tr in child.find_all("tr"):
                    cells = [
                        _clean_text(td.get_text(" ", strip=True))
                        for td in tr.find_all(["th", "td"])
                    ]
                    if any(cells):
                        rows.append(" | ".join(cells))
                if rows:
                    current.text = (current.text + "\n" + "\n".join(rows)).strip()
                continue
        if current.text.strip() or current.images:
            sections.append(current)

    # Drop chrome sections with almost no text and no images.
    sections = [
        s for s in sections
        if len(s.text) > 40 or s.images
    ]

    full_text = "\n\n".join(
        f"{s.heading}\n{s.text}".strip() for s in sections if s.text.strip()
    ).strip()
    content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()

    return ParsedArticle(
        url=url,
        kind="article",
        title=title,
        sections=sections,
        text=full_text,
        content_hash=content_hash,
        breadcrumb=_extract_breadcrumb(soup),
    )


def parse_listing(url: str, html: str) -> dict[str, Any]:
    """Extract child links + title from a folder/category listing page.

    Used only for hierarchy metadata and link discovery — listings are not
    stored as knowledge chunks.
    """
    soup = BeautifulSoup(html, "lxml")
    for sel in ("script", "style", "nav", "footer", "header"):
        for el in soup.select(sel):
            el.decompose()
    title = ""
    if soup.find("h1"):
        title = _clean_text(soup.find("h1").get_text(" ", strip=True))
    if not title and soup.title:
        title = _TITLE_SUFFIX_RE.sub("", soup.title.string or "").strip()
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/support/solutions/" in href and href not in links:
            if href.startswith("/"):
                m = re.match(r"(https?://[^/]+)", url)
                href = (m.group(1) if m else "") + href
            links.append(href)
    return {"url": url, "title": title, "links": links}
