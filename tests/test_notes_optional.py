"""Standalone notes and model merges without reference bindings."""

import subprocess
import sys


def test_native_notes_without_libsbml() -> None:
    """Exercise Markdown, imported notes, full HTML and the native document writer."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.modules["libsbml"] = None
from xml.etree import ElementTree as ET
from sbmlutils.notes import Notes, NotesFormat, detect_format, merge_notes

assert detect_format("<p>unfinished") == NotesFormat.MARKDOWN
assert detect_format("<p>inline</p>") == NotesFormat.HTML
for xml in ("<p>unfinished", '<!DOCTYPE body><body/>'):
    try:
        Notes(xml, format=NotesFormat.HTML)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid XML accepted")
first = Notes("**first**")
assert "<strong>first</strong>" in str(first)
try:
    first.xml
except ImportError as error:
    assert "libsbml" in str(error)
else:
    raise AssertionError("XMLNode should require the reference bindings")
html = '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Keep</title></head><body/></html>'
combined = merge_notes(first, html, "<notes><p>last</p></notes>")
assert combined.count("<body") == 1
assert "<title>Keep</title>" in combined
assert combined.index("first") < combined.index("last")

from sbmlutils.factory import Model
merged = Model.merge_definitions([
    Model("a", notes=first),
    Model("b", notes=html.replace("<body/>", "<body><p>2*3*4</p></body>")),
])
doc = ET.fromstring(merged.get_sbml())
notes = doc.find("{*}model/{*}notes")
assert notes.find("{*}html/{*}head/{*}title").text == "Keep"
assert "".join(notes.find("{*}html/{*}body").itertext()).split() == ["first", "2*3*4"]
assert "Created with" in "".join(doc.find("{*}notes").itertext())
""",
        ],
        check=True,
    )
