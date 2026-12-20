"""Utility functions for reading, writing and validating SBML."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from sbmlutils._libsbml import libsbml
from sbmlutils._native import current_core
from sbmlutils.io import files
from sbmlutils.native import DocumentSource, RustDocument, _split_source
from sbmlutils.validation import (
    SBMLValidationError,
    ValidationOptions,
    ValidationResult,
    _validate_libsbml,
    log_sbml_errors_for_doc,
    validate_doc,
)

logger = logging.getLogger(__name__)


def read_sbml(
    source: DocumentSource,
    promote: bool = False,
    validate: bool = False,
    validation_options: ValidationOptions | None = None,
    *,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    raise_on_error: bool = False,
) -> libsbml.SBMLDocument:
    """Read a path, XML string or Rust snapshot into a libSBML document.

    Args:
        source: SBML path, XML string or open Rust document.
        promote: Promote local parameters to global parameters.
        validate: Report findings for the document after promotion.
        validation_options: Select checks and reporting behavior.
        max_bytes: Limit UTF-8 string or decompressed file bytes.
        allow_external_models: Reject external comp references when false.
        raise_on_error: Validate and raise if the selected checks find errors.

    Raises:
        ValueError: If the input cannot be read or exceeds a restriction.
        SBMLValidationError: If `raise_on_error` is set and validation fails.

    Use `read_sbml_checked` to receive the findings alongside the document.
    """
    if validate or raise_on_error:
        doc, result = read_sbml_checked(
            source,
            promote=promote,
            validation_options=validation_options,
            max_bytes=max_bytes,
            allow_external_models=allow_external_models,
        )
        if raise_on_error and not result.is_valid():
            raise SBMLValidationError(result, "SBML input failed validation")
        return doc
    source, _ = _split_source(source)
    doc, _ = _load_document(
        source, promote, max_bytes, allow_external_models, validate=False
    )
    return doc


def read_sbml_checked(
    source: DocumentSource,
    *,
    promote: bool = False,
    validation_options: ValidationOptions | None = None,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
) -> tuple[libsbml.SBMLDocument, ValidationResult]:
    """Read as in `read_sbml` and return the document and its validation result."""
    source, _ = _split_source(source)
    doc, label = _load_document(
        source, promote, max_bytes, allow_external_models, validate=True
    )
    result = validate_doc(
        doc,
        validation_options=validation_options,
        title=label if files.is_xml_source(source) else str(Path(source).resolve()),
        max_bytes=max_bytes,
        allow_external_models=allow_external_models,
    )
    return doc, result


def _load_document(
    source: Path | str,
    promote: bool,
    max_bytes: int | None,
    allow_external_models: bool,
    *,
    validate: bool,
) -> tuple[libsbml.SBMLDocument, str]:
    """Read a usable document and report read errors once."""
    doc, label = _read_document(source, max_bytes=max_bytes)
    unreadable: list[libsbml.SBMLError] = _read_failures(doc)
    if unreadable:
        raise ValueError(
            f"{label} could not be read:\n"
            + "\n".join(
                f"  E{error.getErrorId()} ({error.getSeverityAsString()}): "
                f"{error.getMessage().strip()}"
                for error in unreadable
            )
        )

    _check_external_models(doc, allow_external_models)

    # promote local parameters
    if promote:
        doc = promote_local_variables(doc)

    # check for errors
    if doc.getNumErrors() > 0:
        if not validate:
            # with `validate` the read errors are part of the validation
            # result, which logs them once
            log_sbml_errors_for_doc(doc)
        logger.error("`read_sbml`: errors encountered while reading the %s.", label)

    return doc, label


def _shorten(source: Path | str, limit: int = 200) -> str:
    """Shorten a source for a message, a string which is not a path can be a document."""
    text = str(source)
    return text if len(text) <= limit else text[:limit] + "..."


def _check_size(source: str | Path, max_bytes: int | None) -> None:
    """Enforce the byte limit before passing an XML string to either engine."""
    if max_bytes is None:
        return
    if max_bytes < 0:
        raise ValueError("max_bytes must be nonnegative")
    if len(str(source)) > max_bytes or len(str(source).encode("utf-8")) > max_bytes:
        raise files.InputSizeLimitError(f"SBML input exceeds max_bytes={max_bytes}")


def _read_xml(xml: str) -> libsbml.SBMLDocument:
    """Reject NUL before the native string reader can silently truncate XML."""
    if "\0" not in xml:
        return libsbml.readSBMLFromString(xml)
    doc = libsbml.SBMLDocument()
    doc.getErrorLog().add(
        libsbml.SBMLError(
            libsbml.BadlyFormedXML,
            doc.getLevel(),
            doc.getVersion(),
            "Embedded NUL in XML",
        )
    )
    return doc


# Restrict the in-memory file path to declared UTF-8. For other encodings
# and missing declarations libSBML needs the exact original bytes.
_UTF8_DECLARATION = re.compile(r"""^<\?xml [^?>]*\bencoding\s*=\s*["'](?i:utf-8)["']""")


def _read_file_content(content: bytes) -> libsbml.SBMLDocument:
    """Parse bounded bytes without reopening the original source."""
    # The string reader prepends a declaration to undeclared XML. This hides
    # errors and shifts every line by one. Use the file reader on a snapshot
    # in that case, and for encodings the string reader cannot carry.
    try:
        xml = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    else:
        if _UTF8_DECLARATION.match(xml):
            return _read_xml(xml)
    with NamedTemporaryFile(suffix=".xml", delete_on_close=False) as snapshot:
        snapshot.write(content)
        snapshot.close()
        return libsbml.readSBMLFromFile(snapshot.name)


def _read_document(
    source: Path | str,
    *,
    max_bytes: int | None = None,
    bounded_content: bytes | None = None,
) -> tuple[libsbml.SBMLDocument, str]:
    """Read a document, enforcing an optional decompressed input limit.

    Bounded reads decompress once before parsing. The resulting document
    keeps the original location so relative comp references still resolve.

    Args:
        source: SBML path or SBML string
        max_bytes: optional limit on UTF-8 string or decompressed file bytes
        bounded_content: file bytes already read under this limit for Rust

    Returns:
        the document with the errors libsbml reported while parsing it, and
        a label of the source for messages, which does not repeat an SBML
        string
    """
    if files.is_xml_source(source):
        _check_size(source, max_bytes)
        return _read_xml(str(source)), "SBML string"

    if max_bytes is not None and max_bytes < 0:
        raise ValueError("max_bytes must be nonnegative")
    if not isinstance(source, Path):
        source = Path(source)

    label = f"SBML file '{_shorten(source)}'"
    # libsbml records the path it reads as the location of the document and
    # resolves the `comp:source` of an external model definition against it;
    # a relative location is resolved wrongly, and a location set as a
    # percent-encoded URI (`Path.as_uri`) is not decoded
    path: Path = source.resolve()
    if max_bytes is None and files.libsbml_can_open(path):
        return libsbml.readSBMLFromFile(str(path)), label

    doc: libsbml.SBMLDocument
    try:
        if max_bytes is None:
            xml = files.read_text(path)
            doc = (
                _read_xml(xml)
                if _UTF8_DECLARATION.match(xml)
                else _read_file_content(xml.encode("utf-8"))
            )
        else:
            if bounded_content is None:
                bounded_content = files.read_bytes(path, max_bytes=max_bytes)
            doc = _read_file_content(bounded_content)
    except files.InputSizeLimitError:
        raise
    except (OSError, ValueError) as err:
        # the error libsbml's own reader reports for the file, so that the
        # failure is part of the document as every other read error
        doc = libsbml.SBMLDocument()
        doc.getErrorLog().add(
            libsbml.SBMLError(
                libsbml.XMLBadUTF8Content
                if isinstance(err, UnicodeDecodeError)
                else libsbml.XMLFileUnreadable,
                doc.getLevel(),
                doc.getVersion(),
                str(err),
            )
        )
    # the location `libsbml.readSBMLFromFile` records for an absolute path
    doc.setLocationURI(f"file:{path}")
    return doc, label


def _check_external_models(doc: libsbml.SBMLDocument, allowed: bool) -> None:
    """Reject external references before any consistency check resolves them."""
    plugin: libsbml.CompSBMLDocumentPlugin | None = doc.getPlugin("comp")
    if not allowed and plugin is not None and plugin.getNumExternalModelDefinitions():
        raise ValueError("External comp model references are disabled")


def _read_failures(doc: libsbml.SBMLDocument) -> list[libsbml.SBMLError]:
    """Get the errors which mean that a document could not be read.

    These are the errors of severity error or fatal which the file system or
    the XML parser reported: a file which cannot be opened, or content which
    is not well-formed XML. The document libsbml returns for them is empty
    or truncated. The errors of the SBML content, e.g. an attribute which an
    element does not have, are not among them: the document was read and
    what is wrong with it is for the validation to report.

    `BadXMLDecl` is both: libsbml reports it for a file without an XML
    declaration, which it reads in full, and for a declaration it cannot
    read, e.g. an unknown encoding, which leaves an empty document. It is
    therefore a failure only if the document holds nothing, neither a model
    nor a comp model definition.

    Args:
        doc: the document as libsbml read it

    Returns:
        the errors which made the document unreadable, empty if it was read
    """
    comp_doc: libsbml.CompSBMLDocumentPlugin | None = doc.getPlugin("comp")
    was_read: bool = doc.getModel() is not None or (
        comp_doc is not None and comp_doc.getNumModelDefinitions() > 0
    )
    failures: list[libsbml.SBMLError] = []
    for k in range(doc.getNumErrors()):
        error: libsbml.SBMLError = doc.getError(k)
        if (
            error.getSeverity() >= libsbml.LIBSBML_SEV_ERROR
            and error.getCategory()
            in (libsbml.LIBSBML_CAT_SYSTEM, libsbml.LIBSBML_CAT_XML)
            and error.getErrorId()
            not in (libsbml.MissingXMLDecl, libsbml.MissingXMLEncoding)
            and not (was_read and error.getErrorId() == libsbml.BadXMLDecl)
        ):
            failures.append(error)
    return failures


def write_sbml(
    doc: libsbml.SBMLDocument,
    filepath: Path | None = None,
    validate: bool = False,
    validation_options: ValidationOptions | None = None,
    program_name: str | None = None,
    program_version: str | None = None,
    *,
    raise_on_error: bool = False,
) -> str | None:
    """Write a document to a file, or return XML when no path is supplied.

    Args:
        doc: Document to serialize.
        filepath: Destination. Parent directories are created automatically.
        validate: Report findings for the serialized file or XML string.
        validation_options: Select checks and reporting behavior.
        program_name: Program name for the SBML writer.
        program_version: Program version for the SBML writer.
        raise_on_error: Validate and raise if the selected checks find errors.
            A written file remains available for diagnosis.

    Raises:
        OSError: If the file cannot be written.
        SBMLValidationError: If `raise_on_error` is set and validation fails.

    Use `write_sbml_checked` to receive the findings alongside the output.
    """
    if validate or raise_on_error:
        xml, result = write_sbml_checked(
            doc,
            filepath,
            validation_options=validation_options,
            program_name=program_name,
            program_version=program_version,
        )
        if raise_on_error and not result.is_valid():
            raise SBMLValidationError(result, "SBML output failed validation")
        return xml
    return _write_output(doc, filepath, program_name, program_version)


def write_sbml_checked(
    doc: libsbml.SBMLDocument,
    filepath: Path | None = None,
    *,
    validation_options: ValidationOptions | None = None,
    program_name: str | None = None,
    program_version: str | None = None,
) -> tuple[str | None, ValidationResult]:
    """Return the usual `write_sbml` value and validation of the serialized output."""
    xml = _write_output(doc, filepath, program_name, program_version)
    source = filepath if filepath is not None else xml
    if not source:
        raise OSError("libSBML could not serialize the document")
    return xml, validate_sbml(source, validation_options)


def _write_output(
    doc: libsbml.SBMLDocument,
    filepath: Path | None,
    program_name: str | None,
    program_version: str | None,
) -> str | None:
    """Serialize a document once, compressing by destination suffix."""
    writer = libsbml.SBMLWriter()
    if program_name:
        writer.setProgramName(program_name)
    if program_version:
        writer.setProgramVersion(program_version)

    # write file
    sbml_str: str | None = None
    if filepath is None:
        sbml_str = writer.writeSBMLToString(doc)
    else:
        filepath = Path(filepath)
        try:
            filepath.parent.mkdir(parents=True, exist_ok=True)
            if files.libsbml_can_open(filepath):
                written: bool = writer.writeSBMLToFile(doc, str(filepath))
                if not written:
                    raise OSError("libsbml's writer refused the path.")
            else:
                # libsbml cannot open a non-ASCII path on Windows, it only
                # serializes the document, which python writes
                text: str = writer.writeSBMLToString(doc)
                if not text:
                    raise OSError("libsbml could not serialize the document.")
                files.write_text(filepath, text)
        except OSError as err:
            raise OSError(f"SBML could not be written to '{filepath}': {err}") from err
    return sbml_str


def validate_sbml(
    source: DocumentSource,
    validation_options: ValidationOptions | None = None,
    title: str | None = None,
    *,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    filepath: Path | None = None,
) -> ValidationResult:
    """Check given SBML source.

    :param filepath: intended location of in-memory XML for relative comp sources

    Validation reports, it never raises for the content of the source: a
    source which cannot be read as SBML, e.g. malformed XML, gives a result
    with the read errors.

    :param source: SBML path, XML string or open Rust document
    :param validation_options: select checks and backend. By default Rust
        validates Core and supported packages. Its profile is partial. Select
        backend="libsbml" for the reference checks or inspect result.complete.
    :param title: title for validation report, the absolute path of a file
        or `SBML string` by default
    :param max_bytes: optional limit on UTF-8 string or decompressed file bytes
    :param allow_external_models: reject comp external model definitions when
        False, before validation can resolve them
    :return: ValidationResult

    :raises IsADirectoryError: if `source` is a directory
    :raises FileNotFoundError: if `source` is no SBML string and no existing file
    :raises ValueError: if an optional input restriction is exceeded
    """
    source, prepared = _split_source(source)
    return _validate_sbml(
        source,
        validation_options,
        title,
        prepared=prepared,
        filepath=filepath,
        max_bytes=max_bytes,
        allow_external_models=allow_external_models,
    )


def _validate_sbml(
    source: str | Path,
    validation_options: ValidationOptions | None,
    title: str | None,
    *,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    prepared: RustDocument | None = None,
    filepath: Path | None = None,
) -> ValidationResult:
    """Check source bytes, optionally reusing the matching writer tree."""
    is_xml = files.is_xml_source(source)
    if not is_xml:
        if files.is_dir(source):
            raise IsADirectoryError(
                f"SBML source is a directory, not an SBML file: '{source}'"
            )
        if not files.is_file(source):
            raise FileNotFoundError(f"SBML file does not exist: '{_shorten(source)}'")
    options = validation_options or ValidationOptions()
    if title is None:
        title = "SBML string" if is_xml else str(Path(source).resolve())
    core = current_core() if options._rust_enabled() else None
    bounded_content: bytes | None = None
    if core is not None:
        from sbmlutils._native.validation import try_validate

        xml: str | None = None
        if is_xml:
            _check_size(source, max_bytes)
            xml = str(source)
        elif max_bytes is None or max_bytes >= 0:
            try:
                if max_bytes is None:
                    xml = files.read_text(Path(source), max_bytes=64 * 1024 * 1024)
                else:
                    bounded_content = files.read_bytes(
                        Path(source), max_bytes=max_bytes
                    )
                    xml = bounded_content.decode("utf-8-sig")
            except files.InputSizeLimitError:
                if max_bytes is not None:
                    raise
            except (OSError, ValueError):
                # Preserve the reference reader's error diagnostics.
                pass
        if (
            xml is not None
            and "\0" not in xml
            and (is_xml or _UTF8_DECLARATION.match(xml))
        ):
            result = try_validate(
                core,
                xml,
                options,
                title,
                source_path=filepath if is_xml else Path(source),
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
                prepared=prepared,
            )
            if result is not None:
                return result

    # Do not retry Rust on a libSBML serialization of a rejected input.
    doc, _ = _read_document(
        source, max_bytes=max_bytes, bounded_content=bounded_content
    )
    if is_xml and filepath is not None:
        doc.setLocationURI(filepath.resolve().as_uri())
    _check_external_models(doc, allow_external_models)
    return _validate_libsbml(doc, options, title)


def promote_local_variables(
    doc: libsbml.SBMLDocument, suffix: str = "_promoted"
) -> libsbml.SBMLDocument:
    """Promotes local variables in SBMLDocument.

    Manipulates SBMLDocument in place!

    :param doc: SBMLDocument
    :param suffix: str suffix for promoted SBML
    :return: SBMLDocument with promoted parameters
    """
    model: libsbml.Model | None = doc.getModel()
    if model is None:
        # local parameters live in the kinetic laws of a model
        logger.debug("No model in SBMLDocument, no local parameters to promote.")
        return doc
    if model.isSetId():
        model.setId(f"{model.getId()}{suffix}")

    # promote local parameters
    props = libsbml.ConversionProperties()
    props.addOption(
        "promoteLocalParameters", True, "Promotes all Local Parameters to Global ones"
    )
    if doc.convert(props) == libsbml.LIBSBML_OPERATION_SUCCESS:
        logger.debug("Promotion of local parameters successful: %s", doc)
    else:
        logger.error("Promotion of local parameters failed: %s", doc)
    return doc
