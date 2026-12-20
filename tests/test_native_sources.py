"""Rust validation of local, nested comp references and source restrictions."""

from pathlib import Path

import pytest

from sbmlutils._native.sources import document_path, external_sources
from sbmlutils.console import quiet
from sbmlutils.io import files, read_sbml, validate_doc, validate_sbml
from sbmlutils.native import validate_sbml_rust
from sbmlutils.validation import ValidationOptions

_CORE = "http://www.sbml.org/sbml/level3/version2/core"
_COMP = "http://www.sbml.org/sbml/level3/version1/comp/version1"
_HEADER = '<?xml version="1.0" encoding="UTF-8"?>'
_LEAF = f"""{_HEADER}
<sbml xmlns="{_CORE}" level="3" version="2">
  <model id="leaf"><listOfParameters>
    <parameter id="k" value="2" constant="true" units="dimensionless"/>
  </listOfParameters></model>
</sbml>"""


def _parent(source: str) -> str:
    return f"""{_HEADER}
<sbml xmlns="{_CORE}" xmlns:c="{_COMP}" level="3" version="2" c:required="true">
  <model id="parent"><c:listOfSubmodels>
    <c:submodel c:id="i" c:modelRef="child"/>
  </c:listOfSubmodels></model>
  <c:listOfExternalModelDefinitions>
    <c:externalModelDefinition c:id="child" c:source="{source}"/>
  </c:listOfExternalModelDefinitions>
</sbml>"""


@pytest.fixture
def local_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Any reference validation of this tree would hide a dispatch regression."""

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Reference validator invoked for a supported comp tree")

    monkeypatch.setattr("sbmlutils.io.sbml._validate_libsbml", unexpected)
    monkeypatch.setattr("sbmlutils.validation._validate_libsbml", unexpected)
    root = tmp_path / "with spaces #1 %20" / "main.xml"
    child = root.parent / "nested" / "child.xml"
    child.parent.mkdir(parents=True)
    root.write_text(_parent("./nested/child.xml"), encoding="utf-8")
    child.write_text(_parent("../leaf%20data.xml.gz"), encoding="utf-8")
    files.write_text(root.parent / "leaf data.xml.gz", _LEAF)
    return root


def test_nested_external_validation(local_tree: Path) -> None:
    """A path and a mutable document carry a location, direct native XML does not."""
    assert validate_sbml_rust(local_tree)["hierarchy"]["status"] == "unresolved"
    with quiet():
        for result in (validate_sbml(local_tree), validate_doc(read_sbml(local_tree))):
            assert result.backend == "rust"
            assert result.rust_report is not None
            assert result.rust_report["hierarchy"]["status"] == "flattened"
            assert result.is_valid(), result.errors

        files.write_text(
            local_tree.parent / "leaf data.xml.gz",
            _LEAF.replace("dimensionless", "missing"),
        )
        invalid = validate_sbml(local_tree, ValidationOptions.specification())
        assert invalid.backend == "rust"
        assert 10313 in {err.error_id for err in invalid.errors}


@pytest.mark.parametrize(
    "options", [ValidationOptions(), ValidationOptions.reference()]
)
def test_invalid_nested_submodel(tmp_path: Path, options: ValidationOptions) -> None:
    """A broken modelRef inside a dependency invalidates the top-level model."""
    root = tmp_path / "main.xml"
    child = tmp_path / "nested" / "child.xml"
    child.parent.mkdir()
    root.write_text(_parent("nested/child.xml"), encoding="utf-8")
    (tmp_path / "leaf.xml").write_text(_LEAF, encoding="utf-8")
    xml = (
        _parent("../leaf.xml").replace("xmlns:c=", "xmlns:comp=").replace("c:", "comp:")
    )
    child.write_text(
        xml.replace('modelRef="child"', 'modelRef="missing"'), encoding="utf-8"
    )
    with quiet():
        for result in (
            validate_sbml(root, options),
            validate_doc(read_sbml(root), options),
        ):
            assert 1020615 in {err.error_id for err in result.errors}


def test_validated_factory_read_reuses_source(
    local_tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve the base path without a second read of the parent model."""
    from sbmlutils.native import use_rust
    from sbmlutils.parser import sbml_to_model

    read = files.read_text
    main_reads = 0

    def counted(path: Path, *, max_bytes: int | None = None) -> str:
        nonlocal main_reads
        if path == local_tree:
            main_reads += 1
        return read(path, max_bytes=max_bytes)

    monkeypatch.setattr(files, "read_text", counted)
    with quiet(), use_rust(allow_fallback=False) as session:
        assert sbml_to_model(local_tree, validate=True).sid == "parent"
        assert session.reads == 1
    assert main_reads == 1


def test_dependency_limits(local_tree: Path) -> None:
    """Check the sum of decompressed dependencies under a separate input budget."""
    limit = local_tree.stat().st_size
    with quiet(), pytest.raises(files.InputSizeLimitError):
        validate_sbml(local_tree, max_bytes=limit)
    with quiet():
        assert validate_sbml(local_tree, max_bytes=4 * limit).is_valid()
    with quiet(), pytest.raises(ValueError, match="External comp"):
        validate_sbml(local_tree, allow_external_models=False)


@pytest.mark.parametrize(
    "source",
    [
        "missing.xml",
        "https://example.invalid/leaf.xml",
        "file://host/leaf.xml",
        "//host/leaf.xml",
    ],
)
def test_unresolved_is_not_success(local_tree: Path, source: str) -> None:
    """Unavailable and nonlocal sources get native validation errors."""
    local_tree.write_text(_parent(source), encoding="utf-8")
    with quiet():
        result = validate_sbml(local_tree)
    assert result.backend == "rust"
    assert not result.is_valid()
    assert result.rust_report is not None
    assert result.rust_report["hierarchy"]["status"] == "unresolved"


def test_external_source_guard(
    local_tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Untrusted inputs, XML comments and foreign namespaces must never trigger reads."""

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Unexpected filesystem read")

    xml = local_tree.read_text(encoding="utf-8")
    monkeypatch.setattr(files, "read_bytes", forbidden)
    for name in (
        "https://example.invalid/a",
        "//remote/a",
        "file://example.invalid/root",
        "%2F%2Fremote/a",
    ):
        assert not external_sources(_parent(name), local_tree)
    assert not external_sources(xml, None)
    with pytest.raises(ValueError, match="External comp"):
        external_sources(xml, local_tree, allow_external_models=False)
    assert not external_sources(xml.replace(_COMP, "urn:test"), local_tree)
    comment = '<!-- <c:externalModelDefinition c:source="nested/child.xml"/> -->'
    assert not external_sources(
        _LEAF.replace("<model ", comment + "<model "), local_tree
    )


def test_location_uri(local_tree: Path) -> None:
    """The file location recorded by libSBML and a quoted URI must both retain spaces."""
    assert document_path(f"file:{local_tree}") == local_tree
    assert document_path(local_tree.as_uri()) == local_tree
    assert document_path("file://foreign/abc") is None
    assert document_path("https://example.invalid/doc.xml") is None
    assert document_path("file:relative.xml") is None
    assert document_path("") is None


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_nested_alias_and_cycle(local_tree: Path, newline: str) -> None:
    """Repeated references that normalize to the same map key load only once."""
    child = local_tree.parent / "nested" / "child.xml"
    xml = _parent("./../nested/child.xml").replace("\n", newline)
    child.write_bytes(xml.encode("utf-8"))
    sources = external_sources(local_tree.read_text(encoding="utf-8"), local_tree)
    assert sources == {"nested/child.xml": xml}
    with quiet():
        result = validate_sbml(local_tree)
    assert result.backend == "rust"
    assert not result.is_valid()


def test_unqualified_comp_ids_keep_error_columns() -> None:
    """Earlier package IDs must not shift errors on the same Unicode line."""
    xml = (
        _parent("missing.xml")
        .replace("c:id=", "id=")
        .replace("\n", "")
        .replace(' id="i"', """ name="Më id='quoted'" id="i" """)
    )
    report = validate_sbml_rust(xml)
    unresolved = [item for item in report["findings"] if item["code"] == 1090101]
    assert len(unresolved) == 1
    assert unresolved[0]["column"] == xml.index("<c:externalModelDefinition") + 1


@pytest.mark.parametrize(
    ("pkg", "element"),
    [
        ("fbc", "geneProduct"),
        ("fbc", "objective"),
        ("fbc", "fluxBound"),
        ("groups", "group"),
        ("groups", "member"),
        ("qual", "qualitativeSpecies"),
        ("layout", "layout"),
        ("layout", "reactionGlyph"),
    ],
)
def test_legacy_package_ids_are_scoped(pkg: str, element: str) -> None:
    """Adapt only the supported package IDs in a Level 3 Version 2 document."""
    from sbmlutils._native.legacy_ids import package_snapshot

    ns = _COMP.replace("/comp/", f"/{pkg}/")
    xml = f"""<sbml xmlns="{_CORE}" xmlns:p="{ns}" level="3" version="2">
<model id="m"><annotation><p:{element} id="annotation"/></annotation>
<!-- <p:{element} id="comment"/> -->
<p:{element} id="adapt"/><p:{element} p:id="ok"/>
<p:{element} id="conflict" p:id="different"/></model></sbml>"""
    assert package_snapshot(xml)[0] == xml.replace('id="adapt"', 'p:id="adapt"')
    v1 = xml.replace("version2/core", "version1/core").replace(
        'version="2"', 'version="1"'
    )
    assert package_snapshot(v1) == (v1, {})
    assert package_snapshot(xml[:-4]) == (xml[:-4], {})


def test_dependency_budget_counts_invalid_utf8(local_tree: Path) -> None:
    """A rejected dependency still consumes the decompressed byte budget."""
    parent = _parent("bad.xml").replace(
        "</c:listOfExternalModelDefinitions>",
        '<c:externalModelDefinition c:id="leaf" c:source="leaf%20data.xml.gz"/>'
        "</c:listOfExternalModelDefinitions>",
    )
    (local_tree.parent / "bad.xml").write_bytes(b"\xff")
    with pytest.raises(files.InputSizeLimitError):
        external_sources(parent, local_tree, max_bytes=len(_LEAF.encode()))


@pytest.mark.parametrize("legacy_parent", [True, False])
def test_mixed_core_versions_are_invalid(local_tree: Path, legacy_parent: bool) -> None:
    """Version mismatches fail even when there are no replacements to expose them."""

    def level_three_v1(xml: str) -> str:
        return xml.replace("version2/core", "version1/core").replace(
            'version="2"', 'version="1"'
        )

    parent = _parent("leaf.xml")
    leaf = _LEAF
    if legacy_parent:
        parent = level_three_v1(parent)
    else:
        leaf = level_three_v1(leaf)
    local_tree.write_text(parent, encoding="utf-8")
    (local_tree.parent / "leaf.xml").write_text(leaf, encoding="utf-8")
    with quiet():
        checked = validate_sbml(local_tree)
    assert checked.backend == "rust"
    assert 1020304 in {error.error_id for error in checked.errors}
    direct = validate_sbml_rust(parent, sources={"leaf.xml": leaf})
    assert 1020304 in {item["code"] for item in direct["findings"]}
    # An unrelated entry in an explicit map cannot make a model invalid.
    unrelated = validate_sbml_rust(_LEAF, sources={"other.xml": level_three_v1(_LEAF)})
    assert not unrelated["findings"]


def test_reference_comp_prefix_in_subprocess(tmp_path: Path) -> None:
    """A noncanonical comp prefix can crash the libSBML 5.22 flattener."""
    import subprocess
    import sys

    parent = tmp_path / "main.xml"
    xml = (
        _parent("leaf.xml")
        .replace(
            "<c:listOfSubmodels>",
            '<listOfParameters><parameter id="q" units="second" constant="true" value="2"/></listOfParameters><c:listOfSubmodels>',
        )
        .replace(
            "</model>",
            '<c:listOfPorts><c:port c:id="item" c:idRef="q"/></c:listOfPorts></model>',
        )
    )
    parent.write_text(xml, encoding="utf-8")
    (tmp_path / "leaf.xml").write_text(_LEAF, encoding="utf-8")
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from pathlib import Path
import sys
import libsbml
from sbmlutils.io import read_sbml, validate_doc, validate_sbml
from sbmlutils.validation import ValidationOptions

path = Path(sys.argv[1])
doc = read_sbml(path)
before = libsbml.writeSBMLToString(doc)
for source, check in ((doc, validate_doc), (path, validate_sbml)):
    result = check(source, ValidationOptions.reference())
    assert result.backend == "libsbml"
    assert result.is_valid(), result.errors
assert libsbml.writeSBMLToString(doc) == before
assert doc.getPlugin("comp").getPrefix() == "c"
from sbmlutils.factory.comp import flatten_sbml_doc
for keep in (False, True):
    doc = read_sbml(path)
    assert flatten_sbml_doc(doc, validate=True, leave_ports=keep) is doc
    assert doc.getModel().getParameter("i__k") is not None
    assert doc.isPackageEnabled("comp") == keep
    if keep:
        assert doc.getModel().getPlugin("comp").getPort(0).getId() == "item"
        assert not doc.getPlugin("comp").getNumExternalModelDefinitions()
        xml = libsbml.writeSBMLToString(doc)
        assert not libsbml.readSBMLFromString(xml).getNumErrors()

""",
            str(parent),
        ],
        check=True,
        timeout=30,
    )


def test_external_bytes_are_preserved(
    local_tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A UTF-8 byte order mark and CRLFs contribute to a comp checksum."""
    from sbmlutils import native

    content = b"\xef\xbb\xbf" + _LEAF.replace("\n", "\r\n").encode()
    leaf = local_tree.parent / "leaf.xml"
    leaf.write_bytes(content)
    xml = _parent("leaf.xml")
    automatic = external_sources(xml, local_tree)
    assert automatic == {"leaf.xml": content.decode("utf-8")}
    provider = native._core()
    validate = provider.validate

    def capture(*args: object, **kwargs: object) -> object:
        assert kwargs["sources"] == automatic
        return validate(*args, **kwargs)

    monkeypatch.setattr(provider, "validate", capture)
    validate_sbml_rust(xml, sources={"leaf.xml": leaf})


def test_external_checksum(local_tree: Path) -> None:
    """Check a nested compressed dependency against its original XML bytes."""
    from sbmlutils.native import _core

    if not getattr(_core(), "VALIDATION_PACKAGE_CORE_IDS", False):
        pytest.skip("Older bindings do not check comp:md5")

    content = b'\xef\xbb\xbf<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">\r\n<model id="leaf" name="\xc3\xa9"/></sbml>\r\n'
    leaf = local_tree.parent / "leaf data.xml.gz"
    files.write_text(leaf, content.decode("utf-8"))
    parent = local_tree.parent / "nested" / "child.xml"
    digest = "c3244a9004052fc089430f999d52b5eb"
    xml = _parent("../leaf%20data.xml.gz").replace(
        "c:source=", f'c:md5="{digest}" c:source='
    )
    parent.write_text(xml, encoding="utf-8")
    with quiet():
        checked = validate_sbml(local_tree)
        assert checked.backend == "rust"
        assert checked.is_valid(), checked.errors
        files.write_text(leaf, content.decode("utf-8-sig"))
        invalid = validate_sbml(local_tree)
    assert invalid.backend == "rust"
    assert 1020306 in {e.error_id for e in invalid.errors}


def test_dependency_map_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bound explicit dependencies by count and total bytes, including names."""
    from sbmlutils._native import sources

    parent = _parent("leaf.xml")
    budget = len(parent.encode()) + len(_LEAF.encode()) + len("leaf.xml")
    monkeypatch.setattr(sources, "_MAX_BYTES", budget - 1)
    with pytest.raises(files.InputSizeLimitError):
        validate_sbml_rust(parent, sources={"leaf.xml": _LEAF})
    monkeypatch.setattr(sources, "_MAX_BYTES", 2 * budget)
    monkeypatch.setattr(sources, "_MAX_SOURCES", 1)
    with pytest.raises(files.InputSizeLimitError):
        validate_sbml_rust(parent, sources={"leaf.xml": _LEAF, "other": _LEAF})
