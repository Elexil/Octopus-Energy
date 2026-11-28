"""Check GraphQL documents against the field names of the schema snapshot.

The snapshot (``fixtures/kraken_schema.json``) has type and field names but no field
types, so a full ``graphql.validate`` is impossible. Instead every inline fragment must
name an existing type and select only fields of that type; all other field names must
exist on at least one type.
"""

from __future__ import annotations

from typing import Any

from graphql import (
    DocumentNode,
    FieldNode,
    InlineFragmentNode,
    OperationDefinitionNode,
    SelectionSetNode,
    parse,
)
import pytest

from custom_components.octopus_energy_de.api import queries

from .conftest import load_fixture

_SCHEMA = load_fixture("kraken_schema.json")["data"]["__schema"]
TYPE_FIELDS: dict[str, set[str]] = {
    t["name"]: {f["name"] for f in t.get("fields") or []} for t in _SCHEMA["types"]
}
ALL_FIELDS: set[str] = set().union(*TYPE_FIELDS.values())
META_FIELDS = {"__typename"}

DOCUMENTS = {
    name: value
    for name, value in vars(queries).items()
    if name.isupper()
    and not name.startswith("_")  # building blocks, included in the full documents
    and isinstance(value, str)
    and name != "GRAPHQL_URL"
}


def _check(selection_set: SelectionSetNode, fragment_type: str | None, problems: list[str]) -> None:
    for selection in selection_set.selections:
        if isinstance(selection, InlineFragmentNode):
            assert selection.type_condition is not None
            type_name = selection.type_condition.name.value
            if type_name not in TYPE_FIELDS:
                problems.append(f"unknown fragment type {type_name}")
                continue
            _check(selection.selection_set, type_name, problems)
        elif isinstance(selection, FieldNode):
            name = selection.name.value
            if name not in META_FIELDS:
                if fragment_type is not None and name not in TYPE_FIELDS[fragment_type]:
                    problems.append(f"{fragment_type}.{name} does not exist")
                elif name not in ALL_FIELDS:
                    problems.append(f"unknown field {name}")
            if selection.selection_set is not None:
                _check(selection.selection_set, None, problems)
        else:  # pragma: no cover - documents use no named fragments
            problems.append(f"unsupported selection {selection.kind}")


def _operations(document: DocumentNode) -> list[OperationDefinitionNode]:
    return [d for d in document.definitions if isinstance(d, OperationDefinitionNode)]


def test_documents_found() -> None:
    assert {"ACCOUNT_QUERY", "BILLS_QUERY", "BILLS_QUERY_BASIC", "MEASUREMENTS_QUERY"} <= set(
        DOCUMENTS
    )


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_document_fields_exist_in_schema(name: str) -> None:
    document = parse(DOCUMENTS[name])
    operations = _operations(document)
    assert len(operations) == 1
    problems: list[str] = []
    _check(operations[0].selection_set, None, problems)
    assert problems == []


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ("{ a { ... on InvoiceType { closingBalance } } }", "InvoiceType.closingBalance"),
        ("{ a { ... on NoSuchType { id } } }", "unknown fragment type NoSuchType"),
        ("{ notAFieldAnywhere123 }", "unknown field notAFieldAnywhere123"),
    ],
)
def test_checker_reports_problems(snippet: str, expected: str) -> None:
    problems: list[str] = []
    operation: Any = _operations(parse(snippet))[0]
    _check(operation.selection_set, None, problems)
    assert any(expected in problem for problem in problems)
