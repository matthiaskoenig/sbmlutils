"""Module for notes.

Notes can be either written in markdown or HTML.
Markdown -> HTML conversion is performed using `markdown-it-py` for the conversion.
No styles for the display are inserted here.
"""

from __future__ import annotations

import logging
import textwrap
from enum import StrEnum
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from markdown_it import MarkdownIt

from sbmlutils._libsbml import available, libsbml

logger = logging.getLogger(__name__)


class NotesFormat(StrEnum):
    """Supported formats for Notes."""

    MARKDOWN = "markdown"
    HTML = "html"


def _well_formed(text: str) -> bool:
    """Check XML syntax without loading the optional reference bindings."""
    try:
        fromstring(text, forbid_dtd=True)
    except (ParseError, DefusedXmlException):
        return False
    return True


def detect_format(notes: str) -> NotesFormat:
    """Detect whether notes are markdown or XHTML.

    The rule is deliberately structural rather than a heuristic on the
    content: notes whose first non-whitespace character is `<` and which
    parse as XML are html, everything else is markdown. A markdown
    paragraph which merely contains an inline tag therefore stays markdown.

    Args:
        notes: the notes string

    Returns:
        `NotesFormat.HTML` for notes which are already markup, else
        `NotesFormat.MARKDOWN`
    """
    stripped = notes.strip()
    if not stripped.startswith("<"):
        return NotesFormat.MARKDOWN

    wrapped = f'<body xmlns="http://www.w3.org/1999/xhtml">{stripped}</body>'
    if available():
        valid = libsbml.XMLNode.convertStringToXMLNode(wrapped) is not None
    else:
        valid = _well_formed(wrapped)
    return NotesFormat.HTML if valid else NotesFormat.MARKDOWN


def _renderer() -> MarkdownIt:
    """Create the markdown renderer which all notes share.

    Constructing a renderer costs more than rendering a short note, so there
    is one for the module. Sharing it between threads is safe: a render keeps
    its state in objects of its own (`StateCore`, `StateBlock`, `StateInline`
    and the `env` of the call) and only reads the renderer, whose
    configuration nothing changes after this function. The one thing a first
    render would write are the rule tables every `Ruler` compiles on demand,
    which are therefore compiled here, while the module is imported.
    """
    renderer = MarkdownIt()
    for ruler in (
        renderer.core.ruler,
        renderer.block.ruler,
        renderer.inline.ruler,
        renderer.inline.ruler2,
    ):
        ruler.getRules("")
    return renderer


_MARKDOWN = _renderer()


def _unwrap(notes: str) -> str:
    """Take the content out of an SBML `<notes>` element.

    The `<notes>` element wraps the xhtml body, parsing it back in must not
    nest a second body inside it.
    """
    stripped = notes.strip()
    if stripped.startswith("<notes"):
        start = stripped.find(">") + 1
        end = stripped.rfind("</notes>")
        return stripped[start:end] if end > start else stripped
    return notes


def _body(html: str) -> str:
    """Put XHTML which is neither a body nor a document into a body."""
    if html.strip().startswith(("<body", "<html")):
        return html.strip()
    return f'<body xmlns="http://www.w3.org/1999/xhtml">\n{html}\n</body>'


class Notes:
    """SBML notes."""

    def __init__(self, notes: str, format: NotesFormat = NotesFormat.MARKDOWN):
        """Initialize notes object."""
        notes = _unwrap(notes)
        if format == NotesFormat.MARKDOWN:
            # remove indentation, markdown to html
            html = _MARKDOWN.render(textwrap.dedent(notes))
        elif format == NotesFormat.HTML:
            html = notes
        else:
            raise ValueError(f"Invalid Notes format: '{format}'")

        if self._load(_body(html)):
            return
        if not available():
            raise ValueError(f"Invalid XHTML notes:\n{self._text}")
        logger.error(
            "XMLNode could not be generated. Most likely syntax error in \n'%s'.",
            self._text,
        )
        raise ValueError(f"XMLNode could not be generated for:\n{self._text}")

    def _load(self, xhtml: str) -> bool:
        """Parse the XHTML of the notes, which is the one parse of a note.

        Args:
            xhtml: the notes as a body or as a complete document

        Returns:
            whether the XHTML is well formed
        """
        self._text = xhtml
        self._xml: libsbml.XMLNode | None = None
        if not available():
            return _well_formed(xhtml)
        self._xml = libsbml.XMLNode.convertStringToXMLNode(xhtml)
        return self._xml is not None

    @classmethod
    def _detected(cls, text: str) -> Notes:
        """Create the notes of a string which does not state its format.

        The result is `Notes(text, format=detect_format(text))`. Building it
        that way parses XHTML twice, once to detect it and once to hold it,
        so XHTML is parsed as the notes it would become, and a string which
        parses is XHTML. That parse answers the detection because it differs
        from the one of `detect_format` only in whitespace and in the wrapping
        element: what parses as notes also parses wrapped in a body. A string
        which does not parse takes the two steps, and so does a `<notes>`
        element which is not the plain wrapper libSBML writes, whose content
        can parse where the element does not.

        Args:
            text: the notes as markdown or as XHTML

        Returns:
            the notes

        Raises:
            ValueError: if the notes are no valid XHTML after rendering
        """
        stripped = text.strip()
        if stripped.startswith("<") and (
            not stripped.startswith("<notes")
            or (stripped.startswith("<notes>") and stripped.endswith("</notes>"))
        ):
            notes = cls.__new__(cls)
            if notes._load(_body(_unwrap(text))):
                return notes
        return cls(text, format=detect_format(text))

    @property
    def xml(self) -> libsbml.XMLNode:
        """Return the reference XML node, requiring the libSBML extra."""
        if self._xml is None:
            raise ImportError(
                "Notes.xml requires sbmlutils[libsbml]. Use str(notes) for XHTML."
            )
        return self._xml

    def __str__(self) -> str:
        """Get the XHTML representation."""
        return self._text if self._xml is None else str(self._xml.toXMLString())


def _merge_xhtml(fragments: list[Notes]) -> str:
    """Combine the bodies in order, preserving an HTML head even for <body/>."""
    from contextlib import ExitStack

    from defusedxml.minidom import parseString

    with ExitStack() as stack:
        roots = [
            stack.enter_context(parseString(str(part), forbid_dtd=True)).documentElement
            for part in fragments
        ]
        root = next((r for r in roots if r.tagName == "html"), roots[0])
        bodies = []
        for element in roots:
            if element.tagName == "body":
                body = element
            else:
                matches = element.getElementsByTagName("body")
                if len(matches) != 1:
                    raise ValueError("HTML notes must have one body.")
                body = matches[0]
            bodies.append(body)
        target = bodies[roots.index(root)]
        children = [child for body in bodies for child in body.childNodes]
        for child in children:
            target.appendChild(child)
        return root.toxml()


def merge_notes(*parts: str | Notes | None) -> str | None:
    """Combine Markdown, XHTML and explicit Notes in order into one XHTML body.

    Blank strings and missing notes are skipped. When any input is a full
    HTML document, the result keeps the first such document's head.
    """
    fragments: list[Notes] = []
    for part in parts:
        if isinstance(part, Notes):
            fragments.append(part)
        elif part is not None and part.strip():
            fragments.append(Notes._detected(part))

    if not fragments:
        return None
    if len(fragments) == 1:
        return str(fragments[0])

    if not available():
        return _merge_xhtml(fragments)

    # Let libSBML combine body and html roots, including a full document
    # appearing after a fragment. Return the XHTML without the SBML wrapper.
    holder = libsbml.Model(3, 2)
    for fragment in fragments:
        status = holder.appendNotes(fragment.xml)
        if status != libsbml.LIBSBML_OPERATION_SUCCESS:
            raise ValueError(
                f"Could not append notes: {libsbml.OperationReturnValue_toString(status)}"
            )
    return str(holder.getNotes().getChild(0).toXMLString())
