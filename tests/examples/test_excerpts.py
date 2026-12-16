"""The code the docs quote from the examples is the examples' code: a Python block that follows a
`<!-- from <file> -->` line must be found in that file, whitespace aside. A `# ...` line in a block
stands for lines left out."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PAGES = [
    "README.md",
    "docs/guides/extending/capability.md",
    "docs/guides/extending/embodiment.md",
]
QUOTE = re.compile(
    r"<!-- from (?P<file>\S+) -->\n```python\n(?P<code>.*?)```", re.DOTALL
)


def _squeezed(code: str) -> str:
    """*code* with what a formatter may change removed: whitespace, and a trailing comma before a
    closing bracket."""
    return re.sub(r",([)\]}])", r"\1", re.sub(r"\s+", "", code))


def _quotes() -> list[tuple[str, str, str]]:
    return [
        (page, match["file"], match["code"])
        for page in PAGES
        for match in QUOTE.finditer((ROOT / page).read_text())
    ]


def test_every_page_that_walks_through_an_example_quotes_it() -> None:
    assert {page for page, _, _ in _quotes()} == set(PAGES)


@pytest.mark.parametrize(("page", "file", "code"), _quotes())
def test_a_quote_is_found_in_the_example_it_names(
    page: str, file: str, code: str
) -> None:
    source = _squeezed((ROOT / file).read_text())
    for part in re.split(r"^\s*# \.\.\.\s*$", code, flags=re.MULTILINE):
        assert _squeezed(part) in source, f"{page}: not in {file}:\n{part}"
