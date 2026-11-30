"""Structural checks for the report converters; Node is needed for Word exports."""
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import md2html


def test_html_joins_wrapped_list_items_and_escaped_table_headers():
    page = md2html.convert("1. First\n   continuation\n2. Second\n\n| \\|C\\| | value |\n|---|---|\n| 8 | 2 |")
    assert "<li>First continuation</li>" in page
    assert "<th>|C|</th>" in page


def _word_converter_available():
    """Node AND the docx package it needs.

    The original guard checked only for Node. node_modules is gitignored, so a fresh clone has
    Node on PATH but not the library, and the test FAILED rather than skipping - handing anyone
    who clones the repo a red suite for a missing optional dependency.
    """
    if shutil.which("node") is None:
        return False
    probe = subprocess.run(["node", "-e", "require('docx')"], capture_output=True,
                           cwd=Path(__file__).resolve().parents[1])
    return probe.returncode == 0


@pytest.mark.skipif(not _word_converter_available(),
                    reason="Word export needs Node and `npm install` (node_modules is not in git)")
def test_word_preserves_list_items_and_restarts_numbering(artifact_dir):
    src, dst = artifact_dir / "source.md", artifact_dir / "report.docx"
    src.write_text("# Test\n\n1. First\n   continuation\n2. Second\n\nParagraph\n\n"
                   "1. Restart\n\n- Bullet\n  continued bullet\n", encoding="utf-8")
    subprocess.run(["node", "tools/md2docx.js", str(src), str(dst)], check=True, capture_output=True)
    with zipfile.ZipFile(dst) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        numbering = ET.fromstring(z.read("word/numbering.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    items = []
    for p in root.findall(".//w:body/w:p", ns):
        num = p.find("w:pPr/w:numPr/w:numId", ns)
        if num is not None:
            items.append(("".join(t.text or "" for t in p.findall(".//w:t", ns)),
                          num.get("{" + ns["w"] + "}val")))
    assert [t for t, _ in items] == ["First continuation", "Second", "Restart", "Bullet continued bullet"]
    assert items[0][1] == items[1][1] != items[2][1]
    assert len(numbering.findall(".//w:start[@w:val='1']", ns)) >= 2
