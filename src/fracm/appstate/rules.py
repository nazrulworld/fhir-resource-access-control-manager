"""Shape rules of App State requests, **experimental** (feature 006 data-model.md §2).

Requirements FR-007 to FR-010.

Bodies are checked step by step, in the order of data-model.md §2; the first failure wins.
Every failure carries one fixed text (contracts/http-behaviour.md "Fixed diagnostics") that
names the rule and never echoes a submitted value.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from fracm.appstate.model import FHIR_ID, StateCode

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from pydantic import JsonValue

__all__ = [
    "ParsedBody",
    "RuleError",
    "check_body",
    "parse_if_match",
    "parse_query",
]

_ALLOWED_KEYS: Final = frozenset({"resourceType", "id", "meta", "code", "subject", "extension"})

TOO_LARGE: Final = "the body exceeds the size limit"
NOT_BASIC: Final = "the body must be a Basic resource"
ELEMENTS: Final = "only resourceType, id, meta, code, subject and extension are allowed"
CREATE_IDS: Final = "id and meta.versionId must not be sent on create"
PRECONDITION: Final = "precondition failed"
CODE: Final = "code.coding must contain exactly one Coding with system and code"
SUBJECT: Final = (
    "subject must be an absolute reference to a supported resource type on the FHIR server"
)
EXTENSION: Final = "extensions must have a url and a value of an allowed type"
QUERY: Final = "search needs exactly one code and one of subject or subject:missing=true"


class RuleError(Exception):
    """A request breaks a shape rule, **experimental**.

    Attributes:
        status: 400, 412 or 413.
        issue: The FHIR issue code.
        text: The fixed diagnostics text (never contains submitted values).
    """

    def __init__(self, status: int, issue: str, text: str) -> None:
        super().__init__(text)
        self.status = status
        self.issue = issue
        self.text = text


@dataclass(frozen=True, slots=True)
class ParsedBody:
    """A checked ``Basic`` body, **experimental**.

    Attributes:
        resource: The parsed JSON object, as sent.
        code: Its single state code.
        subject: Its absolute subject reference, or None.
    """

    resource: dict[str, JsonValue]
    code: StateCode
    subject: str | None


def _invalid(text: str) -> RuleError:
    return RuleError(400, "invalid", text)


def check_subject(reference: object, *, base: str, subject_types: Collection[str]) -> str:
    """Return ``reference`` if it is ``{base}/{Type}/{id}`` with a supported type (step 6).

    Raises:
        RuleError: 400 otherwise.
    """
    if not isinstance(reference, str) or not reference.startswith(f"{base}/"):
        raise _invalid(SUBJECT)
    parts = reference[len(base) + 1 :].split("/")
    if len(parts) != 2 or parts[0] not in subject_types or not FHIR_ID.fullmatch(parts[1]):
        raise _invalid(SUBJECT)
    return reference


def _code(resource: dict[str, JsonValue]) -> StateCode:
    code = resource.get("code")
    codings = code.get("coding") if isinstance(code, dict) else None
    if not isinstance(codings, list) or len(codings) != 1 or not isinstance(codings[0], dict):
        raise _invalid(CODE)
    coding = codings[0]
    system, value = coding.get("system"), coding.get("code")
    if not isinstance(system, str) or not isinstance(value, str):
        raise _invalid(CODE)
    try:
        return StateCode(system, value)
    except ValueError:
        raise _invalid(CODE) from None


_STRING_VALUES: Final = frozenset(
    {
        "valueBase64Binary",
        "valueCanonical",
        "valueCode",
        "valueDate",
        "valueDateTime",
        "valueId",
        "valueInstant",
        "valueMarkdown",
        "valueOid",
        "valueString",
        "valueTime",
        "valueUri",
        "valueUrl",
        "valueUuid",
    }
)
_INTEGER_MINIMUM: Final = {"valueInteger": None, "valueUnsignedInt": 0, "valuePositiveInt": 1}


def _value_ok(key: str, value: object) -> bool:
    """Return whether ``value`` has the JSON type of the FHIR element ``key``.

    Primitive types are checked exactly; any other (complex) type must be a JSON object.
    """
    if key in _STRING_VALUES:
        return isinstance(value, str)
    if key == "valueBoolean":
        return isinstance(value, bool)
    if key in _INTEGER_MINIMUM:
        minimum = _INTEGER_MINIMUM[key]
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and (minimum is None or value >= minimum)
        )
    if key == "valueDecimal":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, dict)


def _check_extensions(resource: dict[str, JsonValue], value_types: Collection[str]) -> None:
    extensions = resource.get("extension")
    if extensions is None:
        return
    if not isinstance(extensions, list):
        raise _invalid(EXTENSION)
    for raw in extensions:
        if not isinstance(raw, dict) or len(raw) != 2 or "url" not in raw:
            raise _invalid(EXTENSION)
        url = raw["url"]
        [value_key] = set(raw) - {"url"}
        if not isinstance(url, str) or "://" not in url or value_key not in value_types:
            raise _invalid(EXTENSION)
        if not _value_ok(value_key, raw[value_key]):
            raise _invalid(EXTENSION)


def check_body(
    body: bytes,
    *,
    record_id: str | None,
    base: str,
    max_bytes: int,
    subject_types: Collection[str],
    extension_value_types: Collection[str],
) -> ParsedBody:
    """Check a create (``record_id`` None) or update body, steps 1-7 of data-model.md §2.

    Raises:
        RuleError: 413, 400 or (update id mismatch) 412 with the step's fixed text.
    """
    if len(body) > max_bytes:
        raise RuleError(413, "too-long", TOO_LARGE)
    try:
        parsed: object = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise _invalid(NOT_BASIC) from None
    if not isinstance(parsed, dict):
        raise _invalid(NOT_BASIC)
    resource = cast("dict[str, JsonValue]", parsed)
    if resource.get("resourceType") != "Basic":
        raise _invalid(NOT_BASIC)
    if set(resource) - _ALLOWED_KEYS:
        raise _invalid(ELEMENTS)
    meta = resource.get("meta")
    if meta is not None and not isinstance(meta, dict):
        raise _invalid(ELEMENTS)
    if record_id is None:
        if "id" in resource or (isinstance(meta, dict) and "versionId" in meta):
            raise _invalid(CREATE_IDS)
    elif resource.get("id") != record_id:
        raise RuleError(412, "conflict", PRECONDITION)
    code = _code(resource)
    subject_value = resource.get("subject")
    subject: str | None = None
    if subject_value is not None:
        if not isinstance(subject_value, dict) or set(subject_value) != {"reference"}:
            raise _invalid(SUBJECT)
        subject = check_subject(subject_value["reference"], base=base, subject_types=subject_types)
    _check_extensions(resource, extension_value_types)
    return ParsedBody(resource, code, subject)


def parse_query(
    pairs: Sequence[tuple[str, str]], *, base: str, subject_types: Collection[str]
) -> tuple[StateCode, str | None]:
    """Return the code and subject (None: global) of a search (FR-002, FR-006).

    Raises:
        RuleError: 400 unless the query is exactly ``code`` plus one of ``subject`` /
            ``subject:missing=true``.
    """
    names = [name for name, _ in pairs]
    if sorted(names) not in (["code", "subject"], ["code", "subject:missing"]):
        raise _invalid(QUERY)
    values = dict(pairs)
    try:
        code = StateCode.parse(values["code"])
    except ValueError:
        raise _invalid(QUERY) from None
    if "subject:missing" in values:
        if values["subject:missing"] != "true":
            raise _invalid(QUERY)
        return code, None
    try:
        return code, check_subject(values["subject"], base=base, subject_types=subject_types)
    except RuleError:
        raise _invalid(QUERY) from None


def parse_if_match(value: str | None) -> int | None:
    """Return the version named by ``If-Match`` (``W/"n"`` or ``"n"``), else None (research R7)."""
    if value is None:
        return None
    tag = value.strip().removeprefix("W/")
    if len(tag) < 3 or not (tag.startswith('"') and tag.endswith('"')):
        return None
    digits = tag[1:-1]
    if not digits.isascii() or not digits.isdigit():
        return None
    return int(digits)
