"""The website in site/: its pictures, its links into the repository and its own anchors exist, and it loads nothing from elsewhere."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
HTML = (SITE / "index.html").read_text(encoding="utf-8")


def heading_anchors(path: Path) -> set[str]:
    heads = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-") for h in heads}


def test_pictures_exist_and_all_are_used():
    used = set(re.findall(r"(?<![\w/])img/[\w.-]+", HTML)) | set(re.findall(r"/flintbox/(img/[\w.-]+)", HTML))
    there = {f"img/{p.name}" for p in (SITE / "img").iterdir()}
    assert used == there


def test_links_into_the_repository():
    links = re.findall(r"HuszarosMark/flintbox/blob/main/([^\"#]+)(?:#([^\"]+))?", HTML)
    assert links
    for path, anchor in links:
        assert (ROOT / path).is_file(), path
        if anchor:
            assert anchor in heading_anchors(ROOT / path), f"{path}#{anchor}"


def test_own_anchors():
    for a in re.findall(r'href="#([^"]+)"', HTML):
        assert f'id="{a}"' in HTML, a


def test_nothing_is_loaded_from_other_servers():
    assert not re.findall(r'(?:src|srcset)="(?:https?:)?//', HTML)
    assert not re.findall(r"url\(['\"]?(?:https?:)?//", HTML)
    assert not re.search(r"<script(?! type=\"application/ld\+json\")", HTML)


def test_data_for_search_engines_is_valid():
    data = json.loads(re.search(r"<script type=\"application/ld\+json\">(.+?)</script>", HTML, re.S)[1])
    canonical = re.search(r'rel="canonical" href="([^"]+)"', HTML)[1]
    assert data["url"] == canonical
    assert canonical in (SITE / "sitemap.xml").read_text(encoding="utf-8")
