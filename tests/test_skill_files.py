"""Static checks on the skill itself: every file it points to exists, and the eval cases are complete."""
import json
import re

import yaml

from conftest import ROOT

SKILL = (ROOT / "SKILL.md").read_text()


def test_frontmatter():
    front = yaml.safe_load(SKILL.split("---")[1])
    assert front["name"] == "independent-qa"
    assert 100 < len(front["description"]) <= 1024


def test_every_referenced_file_exists():
    docs = [ROOT / "SKILL.md", ROOT / "README.md", *(ROOT / "references").glob("*.md")]
    for doc in docs:
        for ref in set(re.findall(r"`((?:scripts|references|assets)/[\w./-]+\.(?:py|md))`", doc.read_text())):
            assert (ROOT / ref).exists(), f"{doc.name} points to missing {ref}"
        for ref in set(re.findall(r"\(((?:references|scripts|assets)/[\w./-]+)\)", doc.read_text())):
            assert (ROOT / ref).exists(), f"{doc.name} links to missing {ref}"


def test_reference_sections_named_in_skill_exist():
    for doc, section in set(re.findall(r"`references/(\w+\.md)` §(\d+)", SKILL)):
        text = (ROOT / "references" / doc).read_text()
        assert re.search(rf"^## {section}\. ", text, re.M), f"{doc} has no section {section}"


def test_markdown_headings_are_not_corrupted():
    for doc in (ROOT / "references").glob("*.md"):
        lines = doc.read_text().splitlines()
        in_code = False
        for i, line in enumerate(lines[:-1]):
            if line.startswith("```"):
                in_code = not in_code
            if not in_code and line.startswith("## "):
                assert not re.match(r"^\d+\. ", lines[i + 1]), f"{doc.name}: stray text right after '{line}'"


def test_eval_cases_are_complete():
    cases = [d for d in (ROOT / "evals").iterdir() if d.is_dir()]
    assert len(cases) >= 6
    for case in cases:
        meta = yaml.safe_load((case / "case.yaml").read_text())
        assert meta["name"] == case.name
        assert (case / "prompt.md").read_text().strip()
        assert list((case / "graders").glob("*.md")), case.name
        assert (case / meta["context"]["scaffold_script"]).exists()
        cfg = case / "files" / ".qa" / "config.yaml"
        if cfg.exists():
            assert isinstance(yaml.safe_load(cfg.read_text()), dict)


def test_trigger_queries_are_balanced():
    queries = json.loads((ROOT / "evals" / "trigger-queries.json").read_text())
    assert sum(q["should_trigger"] for q in queries) == sum(not q["should_trigger"] for q in queries)


def test_readme_clone_url_points_at_this_repo():
    urls = re.findall(r"git clone (\S+)", (ROOT / "README.md").read_text())
    assert urls and all(u.endswith("/independent-qa") for u in urls), urls
