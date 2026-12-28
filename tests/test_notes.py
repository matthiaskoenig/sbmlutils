"""Testing notes."""

import logging
import re

import libsbml
import pytest

from sbmlutils.factory import Document, Model, Parameter
from sbmlutils.factory._core import _xhtml_body_content
from sbmlutils.notes import Notes, NotesFormat, detect_format, merge_notes
from sbmlutils.parser import sbml_to_model


@pytest.mark.parametrize(
    "pattern",
    [
        '<a href="https://example.com">https://example.com</a>',
        "<h2.*>Heading 2</h2>",
        '<img src="./tests.png"/>',
    ],
)
def test_markdown_note(pattern: str) -> None:
    """Test creating a markdown note."""
    p = Parameter(
        "p1",
        value=1.0,
        notes="""
        # Markdown note
        Test this *text* in this `variable`.

            notes = Notes(c.notes)

        ## Heading 2
        <https://example.com>

        <img src="./tests.png" />
        """,
    )
    doc = libsbml.SBMLDocument()
    model: libsbml.Model = doc.createModel()
    sbml_p: libsbml.Parameter = p.create_sbml(model)
    sbml_notes = sbml_p.getNotesString()

    match = re.search(pattern=pattern, string=sbml_notes)
    assert match


notes_data = [
    # headings
    ("# tests", "<h1.*>tests</h1>"),
    ("## tests", "<h2.*>tests</h2>"),
    ("### tests", "<h3.*>tests</h3>"),
    ("#### tests", "<h4.*>tests</h4>"),
    ("##### tests", "<h5.*>tests</h5>"),
    ("###### tests", "<h6.*>tests</h6>"),
    # emphasize
    ("*asterisks*", r"<p.*>[.\s]*<em>asterisks</em>[s\s]*</p>"),
    ("_underscore_", r"<p.*>[\s]*<em>underscore</em>[\s]*</p>"),
    ("**asterisks**", r"<p.*>[\s]*<strong>asterisks</strong>[\s]*</p>"),
    ("__underscores__", r"<p.*>[\s]*<strong>underscores</strong>[\s]*</p>"),
    ("<p>tests</p>", "<p.*>tests</p>"),
    # lists
    (
        """
    1. First item
    2. Second item
    """,
        r"<ol.*>[\s]*<li.*>First item</li>[\s]*<li.*>Second item</li>[\s]*</ol>",
    ),
    (
        """
    * First item
    * Second item
    """,
        r"<ul.*>[\s]*<li.*>First item</li>[\s]*<li.*>Second item</li>[\s]*</ul>",
    ),
    (
        """
    - item
    """,
        r"<ul.*>[\s]*<li.*>item</li>[\s]*</ul>",
    ),
    (
        """
    + item
    """,
        r"<ul.*>[\s]*<li.*>item</li>[\s]*</ul>",
    ),
]


@pytest.mark.parametrize(("note", "expected"), notes_data)
def test_note_markdown(note: str, expected: str) -> None:
    """Test note HTML creation from markdown."""
    notes = Notes(note)
    notes_str = str(notes)
    match = re.search(pattern=expected, string=notes_str)
    assert match


@pytest.mark.parametrize(("note", "expected"), notes_data)
def test_note_sbml(note: str, expected: str) -> None:
    """Test that the notes of the SBML object carry the rendered markdown."""
    doc: libsbml.SBMLDocument = libsbml.SBMLDocument()
    model: libsbml.Model = doc.createModel()
    p = Parameter("p1", notes=note)
    p_sbml: libsbml.Parameter = p.create_sbml(model=model)
    assert p_sbml.isSetNotes()
    assert re.search(pattern=expected, string=p_sbml.getNotesString())


def test_detect_format_markdown() -> None:
    """Test that a markdown string is detected as markdown."""
    assert detect_format("A **glucose** species") == NotesFormat.MARKDOWN


def test_detect_format_html() -> None:
    """Test that an XHTML string is detected as html."""
    notes = '<body xmlns="http://www.w3.org/1999/xhtml"><p>text</p></body>'
    assert detect_format(notes) == NotesFormat.HTML


def test_detect_format_leading_whitespace() -> None:
    """Test that leading whitespace does not hide the markup."""
    notes = '\n  <body xmlns="http://www.w3.org/1999/xhtml"><p>text</p></body>'
    assert detect_format(notes) == NotesFormat.HTML


def test_detect_format_markdown_with_inline_html() -> None:
    """Test that markdown which merely contains a tag stays markdown.

    Only a string which *starts* with markup is html, so a markdown
    paragraph using an inline tag is still rendered as markdown.
    """
    assert detect_format("see <b>this</b> value") == NotesFormat.MARKDOWN


def test_notes_html_is_not_rendered() -> None:
    """Test that html notes are stored verbatim.

    Markdown rendering mutates plain text, `2*3*4` becomes `2<em>3</em>4`,
    which must not happen to notes which came from an SBML file.
    """
    notes = '<body xmlns="http://www.w3.org/1999/xhtml"><p>2*3*4</p></body>'
    assert "2*3*4" in str(Notes(notes, format=NotesFormat.HTML))
    assert "<em>" not in str(Notes(notes, format=NotesFormat.HTML))


def test_xhtml_body_content_self_closing_body_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a self-closing body without a closing tag is handled loudly.

    `<body .../>` has no `</body>` to search for. The empty result is
    correct (a self-closed body has no content), but it must be reached
    through an explicit guard and a logged warning rather than by accident
    of the slice indices, so that genuinely malformed input is not silently
    swallowed.
    """
    notes = '<body xmlns="http://www.w3.org/1999/xhtml"/>'
    with caplog.at_level(logging.WARNING, logger="sbmlutils"):
        content = _xhtml_body_content(notes)
    assert content == ""
    assert any("</body>" in record.getMessage() for record in caplog.records)


#: a complete XHTML document as notes, the form CellDesigner writes
HTML_NOTES: str = (
    '<html xmlns="http://www.w3.org/1999/xhtml">'
    "<head><title>t</title></head>"
    "<body><p>2*3*4</p></body>"
    "</html>"
)


def test_notes_html_root_is_kept() -> None:
    """Test that notes rooted at `<html>` are not wrapped into a body.

    SBML allows a complete XHTML document as notes. Wrapping it into a body
    nests an `<html>` inside a `<body>`, which is not valid XHTML.
    """
    notes = str(Notes(HTML_NOTES, format=NotesFormat.HTML))
    assert notes.startswith("<html")
    assert notes.count("<body") == 1
    assert "<title>t</title>" in notes


def test_xhtml_body_content_of_html_root() -> None:
    """Test that the content of the body of an `<html>` document is found.

    The content used to be sliced from the first `>`, which is the end of
    the `<html>` tag, so the head and the opening body tag were part of it.
    """
    assert _xhtml_body_content(HTML_NOTES) == "<p>2*3*4</p>"


def _make_model() -> Model:
    """Create a minimal model for `Document` notes tests.

    Returns:
        a `Model` with only an `sid`, sufficient to construct a `Document`
    """
    return Model(sid="m1")


def test_document_notes_merges_markdown() -> None:
    """Test that Document merges user markdown notes with the attribution.

    The merged notes must be a single well formed body: the markdown must
    be rendered, the sbmlutils attribution must still be present, and the
    two fragments must not nest one body inside another.
    """
    doc = Document(model=_make_model(), notes="some **markdown**")
    assert doc.notes is not None
    assert doc.notes.count("<body") == 1
    assert "<strong>markdown</strong>" in doc.notes
    assert "Created with" in doc.notes

    sbml_doc = doc.create_sbml()
    assert sbml_doc.getNumErrors() == 0


def test_document_notes_merges_html_verbatim() -> None:
    """Test that Document merges user html notes without re-rendering them.

    Html notes must survive the merge untouched, next to the sbmlutils
    attribution, in a single body.
    """
    html = '<body xmlns="http://www.w3.org/1999/xhtml"><p>2*3*4</p></body>'
    doc = Document(model=_make_model(), notes=Notes(html, format=NotesFormat.HTML))
    assert doc.notes is not None
    assert doc.notes.count("<body") == 1
    assert "2*3*4" in doc.notes
    assert "<em>" not in doc.notes
    assert "Created with" in doc.notes

    sbml_doc = doc.create_sbml()
    assert sbml_doc.getNumErrors() == 0


def test_document_default_notes_are_rendered_html() -> None:
    """Test that the default sbmlutils attribution is rendered html.

    This pins the original bug: the attribution notice used to be stored as
    raw markdown and, once notes were normalized to xhtml at construction,
    it had to still come out as rendered html rather than literal markdown
    text such as `[https://...](...)`.
    """
    doc = Document(model=_make_model())
    assert doc.notes is not None
    assert doc.notes.count("<body") == 1
    assert '<a href="https://github.com/matthiaskoenig/sbmlutils">' in doc.notes
    assert "[https://github.com/matthiaskoenig/sbmlutils]" not in doc.notes

    sbml_doc = doc.create_sbml()
    assert sbml_doc.getNumErrors() == 0


def test_document_notes_merges_html_root() -> None:
    """Test that Document merges notes rooted at `<html>` into their body.

    The attribution goes at the end of the body of the notes, which keep
    their root and their head, rather than a second body nested in them.
    """
    doc = Document(
        model=_make_model(), notes=Notes(HTML_NOTES, format=NotesFormat.HTML)
    )
    assert doc.notes is not None
    assert doc.notes.startswith("<html")
    assert doc.notes.count("<body") == 1
    assert "<title>t</title>" in doc.notes
    assert "2*3*4" in doc.notes
    assert doc.notes.index("Created with") < doc.notes.index("</body>")

    sbml_doc = doc.create_sbml()
    assert sbml_doc.getNumErrors() == 0
    assert sbml_doc.getNotesString().count("<body") == 1


@pytest.mark.parametrize("import_first", [False, True])
def test_merge_imported_model_notes(import_first: bool) -> None:
    """Preserve imported XHTML and Markdown through a model merge and reload."""
    original = Document(Model("original", notes=HTML_NOTES)).create_sbml()
    imported = sbml_to_model(libsbml.writeSBMLToString(original))
    authored = Model("authored", notes="# New **text**")
    models = [imported, authored] if import_first else [authored, imported]
    merged = Model.merge_definitions([models[0], Model("empty"), models[1]])
    xml = libsbml.writeSBMLToString(Document(merged).create_sbml())
    reloaded = libsbml.readSBMLFromString(xml)
    assert reloaded.getNumErrors() == 0
    notes = reloaded.getModel().getNotesString()
    assert notes.count("<body") == notes.count("<html") == 1
    assert "<title>t</title>" in notes
    assert (notes.index("2*3*4") < notes.index("<strong>text</strong>")) == import_first
    assert imported.notes
    assert "New" not in imported.notes


def test_merge_notes() -> None:
    """Combine explicit notes, Markdown and SBML notes without nested wrappers."""
    assert merge_notes(None, " ") is None
    first = Notes("<p>2*3*4</p>", format=NotesFormat.HTML)
    assert merge_notes(None, first) == str(first)
    notes = merge_notes(first, "**middle**", "<notes><p>last</p></notes>")
    assert notes
    assert notes.count("<body") == 1
    assert "<notes" not in notes
    assert (
        notes.index("2*3*4")
        < notes.index("<strong>middle</strong>")
        < notes.index("last")
    )


#: notes whose format is detected: markdown, fragments, the bodies and the
#: `<notes>` wrapper of a document, and strings which only look like one
_DETECTED_NOTES = [
    "plain *markdown*",
    "    indented\n    markdown",
    "<p>fragment</p>",
    "<p>one</p><p>two</p>",
    "  <p>surrounded</p>\n",
    "<b>bold</b> start of a paragraph",
    "<br> is no XML",
    "<p>unfinished",
    "< 5 is small",
    '<body xmlns="http://www.w3.org/1999/xhtml"><p>body</p></body>',
    "<body><p>no namespace</p></body>",
    "<body/>",
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
    "<body><p>document</p></body></html>",
    '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>wrapped</p></body></notes>',
    '<notes>\n  <body xmlns="http://www.w3.org/1999/xhtml">\n    <p>a</p>\n  </body>\n</notes>',
    "<notes><p>fragment in notes</p></notes>",
    "<notes></notes>",
    "<notes/>",
    '<notes class="x"><p>attribute</p></notes>',
    "<notes><p>unfinished</notes>",
    "<notes>a</notes> junk <b>",
    "<notes>a</notes><p>after</p>",
    "<notesfoo>a</notes>",
    "<notes foo>a</notes>",
    '<?xml version="1.0"?><p>declaration</p>',
    "<!-- comment --><p>after a comment</p>",
    "<x:p>undeclared prefix</x:p>",
    "<p>entity &amp; &lt;</p>",
    "<p>unknown &entity;</p>",
]


def _notes_or_error(text: str, format: NotesFormat) -> str:
    try:
        return str(Notes(text, format=format))
    except ValueError:
        return "ValueError"


@pytest.mark.parametrize("text", _DETECTED_NOTES)
def test_merge_notes_is_notes_of_detected_format(text: str) -> None:
    """One string is merged into the `Notes` of the format detected for it.

    `merge_notes` parses XHTML once and reads the format off that parse. The
    two public steps, `detect_format` and `Notes`, define what it returns.
    """
    expected = _notes_or_error(text, detect_format(text))
    try:
        merged = merge_notes(text)
    except ValueError:
        merged = "ValueError"
    assert merged == expected


@pytest.fixture
def parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every string libSBML parses into an `XMLNode`."""
    parsed: list[str] = []
    convert = libsbml.XMLNode.convertStringToXMLNode

    def spy(xml: str, *args: object) -> libsbml.XMLNode | None:
        parsed.append(xml)
        node: libsbml.XMLNode | None = convert(xml, *args)
        return node

    monkeypatch.setattr(libsbml.XMLNode, "convertStringToXMLNode", spy)
    return parsed


@pytest.mark.parametrize(
    "text",
    [
        "plain *markdown*",
        "<p>fragment</p>",
        '<body xmlns="http://www.w3.org/1999/xhtml"><p>body</p></body>',
        '<notes>\n  <body xmlns="http://www.w3.org/1999/xhtml">\n    <p>a</p>\n  </body>\n</notes>',
    ],
)
def test_notes_are_parsed_once(parses: list[str], text: str) -> None:
    """The notes of an element are parsed once when the element is created.

    The format of XHTML notes was detected with one parse and the notes were
    built with a second one.
    """
    parameter = Parameter("p", 1.0, notes=text)
    assert parameter.notes
    assert len(parses) == 1


def test_markdown_renderer_is_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """Notes are rendered by one renderer, which no note constructs."""
    import sbmlutils.notes

    expected = str(Notes("a *note*"))

    def construct() -> None:
        raise AssertionError("a markdown renderer was constructed for a note")

    monkeypatch.setattr(sbmlutils.notes, "MarkdownIt", construct)
    assert str(Notes("a *note*")) == expected


def test_markdown_renderer_in_threads() -> None:
    """The shared renderer keeps no state of a render, so threads can share it."""
    from concurrent.futures import ThreadPoolExecutor

    texts = [
        f"# Heading {k}\n\n[link {k}][ref]\n\n- *item* `{k}`\n\n[ref]: https://example.org/{k}\n"
        for k in range(200)
    ]
    expected = [str(Notes(text)) for text in texts]
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda text: str(Notes(text)), texts)) == expected
