"""Experimental notices and specification links for the fracm documentation.

Provides:

* the ``experimental`` directive, which renders the one standard notice for experimental
  SMART App Launch features (FR-008);
* the ``fracm_status`` front-matter key: ``experimental`` inserts that notice under the page
  title, ``stable`` (the default) does nothing;
* the ``spec`` role, linking to a page of the SMART App Launch v2.2.0 guide.

RFC links use Sphinx's built-in ``rfc`` role; ``conf.py`` points it at rfc-editor.org.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Final

from docutils import nodes
from docutils.parsers.rst import Directive
from sphinx.util import logging

if TYPE_CHECKING:
    from collections.abc import Sequence

    from docutils.parsers.rst.states import Inliner
    from sphinx.application import Sphinx
    from sphinx.util.typing import ExtensionMetadata

__all__ = [
    "EXPERIMENTAL_TEXT",
    "SMART_BASE",
    "ExperimentalDirective",
    "experimental_notice",
    "setup",
    "spec_role",
]

logger = logging.getLogger(__name__)

SMART_BASE: Final = "https://hl7.org/fhir/smart-app-launch/STU2.2/"
EXPERIMENTAL_TEXT: Final = (
    "This feature is experimental in SMART App Launch v2.2.0; its API may change in minor releases."
)
STATUS_KEY: Final = "fracm_status"
STATUSES: Final = frozenset({"stable", "experimental"})


def experimental_notice(extra: Sequence[nodes.Node] = ()) -> nodes.admonition:
    """Build the standard experimental notice.

    Args:
        extra: Further body nodes appended after the standard sentence.

    Returns:
        An admonition node with the class ``fracm-experimental``.
    """
    notice = nodes.admonition(classes=["fracm-experimental"])
    notice += nodes.title(text="Experimental")
    notice += nodes.paragraph(text=EXPERIMENTAL_TEXT)
    notice.extend(extra)
    return notice


class ExperimentalDirective(Directive):
    """``experimental`` directive: the standard notice plus optional explanatory content."""

    has_content: ClassVar[bool] = True

    def run(self) -> list[nodes.Node]:
        """Render the notice, parsing any directive content into it."""
        container = nodes.Element()
        if self.content:
            self.state.nested_parse(self.content, self.content_offset, container)
        return [experimental_notice(container.children)]


def _link(rawtext: str, text: str, uri: str) -> nodes.reference:
    return nodes.reference(rawtext, text, refuri=uri, classes=["fracm-spec-link"])


def spec_role(
    name: str,
    rawtext: str,
    text: str,
    lineno: int,
    inliner: Inliner,
    options: dict[str, object] | None = None,
    content: Sequence[str] = (),
) -> tuple[list[nodes.Node], list[nodes.system_message]]:
    """Link ``{spec}`app-launch.html#step-1``` to the SMART App Launch v2.2.0 page."""
    target = text.strip()
    page, _, anchor = target.partition("#")
    label = f"SMART {page.removesuffix('.html')}" + (f" §{anchor}" if anchor else "")
    return [_link(rawtext, label, SMART_BASE + target)], []


def _insert_status_notice(app: Sphinx, doctree: nodes.document) -> None:
    docname = app.env.docname
    status = app.env.metadata[docname].get(STATUS_KEY, "stable")
    if status not in STATUSES:
        logger.warning(
            "%s must be one of %s, not %r", STATUS_KEY, sorted(STATUSES), status, location=docname
        )
        return
    if status != "experimental":
        return
    section = next(iter(doctree.findall(nodes.section)), None)
    if section is None:
        logger.warning("experimental page has no title", location=docname)
        return
    title_index = section.first_child_matching_class(nodes.title)
    section.insert(0 if title_index is None else title_index + 1, experimental_notice())


def setup(app: Sphinx) -> ExtensionMetadata:
    """Register the directive, roles and front-matter handling."""
    app.add_directive("experimental", ExperimentalDirective)
    app.add_role("spec", spec_role)
    app.connect("doctree-read", _insert_status_notice)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}
