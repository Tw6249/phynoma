from docindex import BrokenLink, extract_headings, extract_links, index_docs, parse_frontmatter, slugify


def test_frontmatter_inline_and_multiline_lists():
    src = """---
title: "API Reference"
tags: [rest, v2, auth]
authors:
  - Alice
  - Bob
---
# Heading
Body text
"""
    meta, body = parse_frontmatter(src)
    assert meta == {"title": "API Reference", "tags": ["rest", "v2", "auth"], "authors": ["Alice", "Bob"]}
    assert body.startswith("# Heading")

    meta2, body2 = parse_frontmatter("# Plain doc\nNo frontmatter")
    assert meta2 == {} and body2.startswith("# Plain doc")


def test_headings_slug_dedup_and_code_fence_ignore():
    md = """# Overview
```markdown
# Fake Heading Inside Code
```
## Setup & Config!
## Setup & Config!
### Setup & Config!
"""
    hs = extract_headings(md)
    assert [(h.level, h.slug) for h in hs] == [
        (1, "overview"),
        (2, "setup-config"),
        (2, "setup-config-1"),
        (3, "setup-config-2"),
    ]


def test_extract_links_filters_external_images_and_code():
    md = """See [Guide](guides/setup.md#install) and [Local](#top).
Ignore ![img](pic.png), [Web](https://example.com), [Mail](mailto:a@b.com), and `[fake](nope.md)`.
```md
[inside-fence](ghost.md)
```
"""
    links = extract_links(md)
    assert [(l.text, l.target_path, l.anchor) for l in links] == [
        ("Guide", "guides/setup.md", "install"),
        ("Local", "", "top"),
    ]


def test_index_docs_broken_links_and_orphans(tmp_path):
    (tmp_path / "guides").mkdir()
    (tmp_path / "index.md").write_text(
        "---\ntitle: Home\n---\n# Home\n[Setup](guides/setup.md#step-1)\n[Broken](missing.md)\n",
        encoding="utf-8",
    )
    (tmp_path / "guides" / "setup.md").write_text(
        "# Setup\n## Step 1\n## Step 1\n[Back](../index.md#home)\n[Second](#step-1-1)\n[BadAnchor](../index.md#nope)\n",
        encoding="utf-8",
    )
    (tmp_path / "orphan.md").write_text("# Lonely\n[Escape](../../etc/passwd)\n", encoding="utf-8")

    rep = index_docs(tmp_path)
    assert set(rep.docs) == {"index.md", "guides/setup.md", "orphan.md"}
    assert rep.docs["index.md"].meta["title"] == "Home"
    assert rep.orphans == ["orphan.md"]
    reasons = {(b.source, b.target, b.reason) for b in rep.broken_links}
    assert ("index.md", "missing.md", "missing_file") in reasons
    assert ("guides/setup.md", "../index.md#nope", "missing_anchor") in reasons
    assert ("orphan.md", "../../etc/passwd", "missing_file") in reasons
    assert len(rep.broken_links) == 3
