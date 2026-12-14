"""Parser tests against a real saved help-center article (fixture)."""
from __future__ import annotations

from pathlib import Path

from ingestion.parser import parse_article_html, parse_listing

FIXTURE = Path(__file__).parent / "fixtures" / "article_sample.html"
ARTICLE_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "12000100529-design-settings-homepage-select-content-to-display-"
    "streaming-blog-articles-with-sidebar"
)


def _load() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def test_extracts_title():
    art = parse_article_html(ARTICLE_URL, _load())
    assert "Streaming Blog Articles" in art.title
    assert "Brilliant Directories Documentation" not in art.title


def test_extracts_sections_with_headings():
    art = parse_article_html(ARTICLE_URL, _load())
    headings = [s.heading for s in art.sections]
    assert len(art.sections) >= 3
    # h2 structure observed on the live page
    assert any("Display Options" in h for h in headings)
    assert any("Visual Guide" in h for h in headings)


def test_text_is_substantial_and_hash_stable():
    art1 = parse_article_html(ARTICLE_URL, _load())
    art2 = parse_article_html(ARTICLE_URL, _load())
    assert len(art1.text) > 500
    assert art1.content_hash == art2.content_hash
    # changed in-body content -> different hash (drives daily re-ingest)
    changed = _load().replace("Display Options", "Display Choices", 1)
    art3 = parse_article_html(ARTICLE_URL, changed)
    assert art3.content_hash != art1.content_hash


def test_images_captured_with_context_not_decorative():
    art = parse_article_html(ARTICLE_URL, _load())
    imgs = art.all_images
    assert len(imgs) >= 3, "article body screenshots must be captured"
    # decorative banners/logos excluded
    for img in imgs:
        assert "countdownmail" not in img.url
        assert "brilliantdirectories-logo" not in img.url
    # freshdesk screenshots keep heading context for vision fallback
    assert any(img.heading for img in imgs)


def test_no_nav_chrome_in_text():
    art = parse_article_html(ARTICLE_URL, _load())
    assert "Copyright" not in art.text
    assert art.text.count("http") < 5  # raw link soup would blow this up


def test_listing_parser_finds_child_links():
    html = """
    <html><head><title>Email FAQ | BD Support</title></head>
    <body><nav>nav</nav>
    <div class="content">
      <h1>Email FAQ</h1>
      <a href="/support/solutions/articles/120001-email-1">Email 1</a>
      <a href="https://support.brilliantdirectories.com/support/solutions/folders/99">Folder</a>
      <a href="/support/search">search</a>
    </div></body></html>
    """
    out = parse_listing("https://support.brilliantdirectories.com/support/solutions/folders/1", html)
    assert out["title"] == "Email FAQ"
    assert any("articles/120001-email-1" in l for l in out["links"])
    assert all("support/search" not in l for l in out["links"])


def test_empty_page_does_not_crash():
    art = parse_article_html("https://example.com/x", "<html><body></body></html>")
    assert art.title
    assert art.content_hash
