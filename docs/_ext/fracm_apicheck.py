"""Build-time checks that keep the fracm documentation complete and honest.

Every problem is reported as a Sphinx warning, so a ``-W`` build fails on it.

Page checks (FR-004, FR-007, FR-012, FR-022):

* every page has a ``html_meta.description`` front-matter entry of at most 160 characters;
* a Python code block is a doctest, a ``literalinclude`` of a tested file, or a ``code-block``
  explicitly marked ``:class: fragment`` with a ``:caption:`` that says why it cannot run;
* every guide (``guides/*`` except the index) has the required sections in order.

API checks (FR-009, SC-002):

* every name in the ``__all__`` of each public ``fracm`` package has a reference entry;
* no public object documented by autodoc has an empty docstring.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from docutils import nodes
from sphinx.errors import PycodeError
from sphinx.ext import intersphinx
from sphinx.pycode import ModuleAnalyzer
from sphinx.util import logging

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sphinx.addnodes import pending_xref
    from sphinx.application import Sphinx
    from sphinx.environment import BuildEnvironment
    from sphinx.ext.autodoc import Options
    from sphinx.util.typing import ExtensionMetadata

__all__ = [
    "BARE_TYPES",
    "DESCRIPTION_LIMIT",
    "GUIDE_OPTIONAL",
    "GUIDE_SECTIONS",
    "PYTHON_LANGUAGES",
    "ApiEntry",
    "ApiIndex",
    "api_index",
    "check_guide_sections",
    "missing_api_entries",
    "setup",
]

logger = logging.getLogger(__name__)

DESCRIPTION_LIMIT: Final = 160
GUIDE_SECTIONS: Final = (
    "Purpose",
    "Prerequisites",
    "Example",
    "Configuration",
    "Security considerations",
    "Specification references",
)
GUIDE_OPTIONAL: Final = frozenset({"Troubleshooting", "Next steps"})
PYTHON_LANGUAGES: Final = frozenset({"python", "py", "python3", "py3", "pycon", "ipython"})
API_PAGES: Final = "reference/api/_autosummary/"
VALUE_LIMIT: Final = 100
# Annotations autodoc cannot evaluate (imported only under TYPE_CHECKING) arrive as bare names.
BARE_TYPES: Final = {
    "datetime": "datetime.datetime",
    "timedelta": "datetime.timedelta",
    "UUID": "uuid.UUID",
    "Path": "pathlib.Path",
    "Mapping": "collections.abc.Mapping",
    "Sequence": "collections.abc.Sequence",
    "Callable": "collections.abc.Callable",
    "Awaitable": "collections.abc.Awaitable",
    "AsyncIterator": "collections.abc.AsyncIterator",
    "JsonValue": "pydantic.JsonValue",
    "AsyncEngine": "sqlalchemy.ext.asyncio.AsyncEngine",
    "AsyncConnection": "sqlalchemy.ext.asyncio.AsyncConnection",
    "AsyncSession": "sqlalchemy.ext.asyncio.AsyncSession",
    "MetaData": "sqlalchemy.schema.MetaData",
}


@dataclass
class _State:
    """Per-build bookkeeping (kept on the environment so parallel reads merge)."""

    fragments: list[str] = field(default_factory=list[str])


def _state(env: BuildEnvironment) -> _State:
    state: _State | None = getattr(env, "fracm_apicheck", None)
    if state is None:
        state = _State()
        env.fracm_apicheck = state  # type: ignore[attr-defined]  # Sphinx's documented env-extension pattern
    return state


# --------------------------------------------------------------------------- page checks


def check_guide_sections(titles: Sequence[str]) -> str | None:
    """Check the second-level section titles of a guide.

    Args:
        titles: The titles of the page's second-level sections, in order.

    Returns:
        A description of the problem, or ``None`` when the guide follows the skeleton.
    """
    unknown = [t for t in titles if t not in GUIDE_SECTIONS and t not in GUIDE_OPTIONAL]
    if unknown:
        return f"unexpected guide sections {unknown}; allowed are {list(GUIDE_SECTIONS)} plus " + (
            f"{sorted(GUIDE_OPTIONAL)}"
        )
    required = [t for t in titles if t in GUIDE_SECTIONS]
    if required != list(GUIDE_SECTIONS):
        return f"guide sections must be {list(GUIDE_SECTIONS)} in this order, found {required}"
    return None


def _description(doctree: nodes.document) -> str | None:
    for meta in doctree.findall(nodes.meta):
        if meta.get("name") == "description":
            content: str = meta.get("content", "")
            return content
    return None


def _is_literalinclude(block: nodes.literal_block, page_source: str) -> bool:
    source = block.get("source")
    return isinstance(source, str) and Path(source).resolve() != Path(page_source).resolve()


def _is_fragment(block: nodes.literal_block) -> bool:
    if "fragment" not in block["classes"]:
        return False
    wrapper = block.parent
    return (
        isinstance(wrapper, nodes.container)
        and "literal-block-wrapper" in wrapper["classes"]
        and any(isinstance(child, nodes.caption) for child in wrapper.children)
    )


def _check_page(app: Sphinx, doctree: nodes.document) -> None:
    env = app.env
    docname = env.docname
    page_source = env.doc2path(docname)

    description = _description(doctree)
    if description is None:
        logger.warning("page has no html_meta.description front matter", location=docname)
    elif len(description) > DESCRIPTION_LIMIT:
        logger.warning(
            "html_meta.description is %d characters; the limit is %d",
            len(description),
            DESCRIPTION_LIMIT,
            location=docname,
        )

    # Docstring examples on the generated API pages run under ``pytest --doctest-modules``.
    blocks = () if docname.startswith(API_PAGES) else doctree.findall(nodes.literal_block)
    for block in blocks:
        if block.get("language") not in PYTHON_LANGUAGES or "testnodetype" in block:
            continue
        if _is_literalinclude(block, str(page_source)):
            continue
        if _is_fragment(block):
            _state(env).fragments.append(f"{docname}:{block.line or '?'}")
            continue
        logger.warning(
            "Python code must be a doctest, a literalinclude of a tested example, or a "
            "code-block with ':class: fragment' and a ':caption:' saying why it cannot run",
            location=block,
        )

    if docname.startswith("guides/") and docname != "guides/index":
        page = next(iter(doctree.findall(nodes.section)), None)
        titles = (
            []
            if page is None
            else [
                child[0].astext()
                for child in page.children
                if isinstance(child, nodes.section) and child.children
            ]
        )
        problem = check_guide_sections(titles)
        if problem is not None:
            logger.warning(problem, location=docname)


def _purge(app: Sphinx, env: BuildEnvironment, docname: str) -> None:
    state = _state(env)
    state.fragments = [f for f in state.fragments if not f.startswith(f"{docname}:")]


def _merge(
    app: Sphinx,
    env: BuildEnvironment,
    docnames: Iterable[str],
    other: BuildEnvironment,
) -> None:
    _state(env).fragments.extend(_state(other).fragments)


# --------------------------------------------------------------------------- API checks


@dataclass(frozen=True)
class ApiEntry:
    """One name of a public package's ``__all__``, as the reference renders it.

    Attributes:
        name: The exported name.
        kind: ``class``, ``exception``, ``function`` or ``data``.
        owner: Public name of the entry that documents the object: ``package.name`` itself, or
            the entry in the package that defines the object when this name only re-exports it.
        reexport: Whether ``owner`` is another package's entry.
        long_value: Whether a constant's value is too long to show in its signature.
    """

    name: str
    kind: str
    owner: str
    reexport: bool
    long_value: bool


@dataclass(frozen=True)
class ApiIndex:
    """Where every public object is documented.

    Attributes:
        entries: Per package, its ``__all__`` entries in declaration order.
        canonical: Defining path (``module.qualname``) → public name of the documenting entry.
        aliases: Every exported public name → public name of the documenting entry.
    """

    entries: dict[str, list[ApiEntry]]
    canonical: dict[str, str]
    aliases: dict[str, str]


def _kind(obj: object) -> str:
    if inspect.isclass(obj):
        return "exception" if issubclass(obj, BaseException) else "class"
    if inspect.isfunction(obj) or inspect.isbuiltin(obj):
        return "function"
    return "data"


def _defined_at(obj: object) -> str | None:
    module = getattr(obj, "__module__", None)
    qualname = getattr(obj, "__qualname__", None)
    if inspect.isclass(obj) or inspect.isfunction(obj):
        return f"{module}.{qualname}"
    return None


def api_index(packages: Sequence[str]) -> ApiIndex:
    """Decide which page documents each public object.

    An object exported by several packages is documented once: by the package whose name is the
    longest prefix of the object's defining module, or else by the first package (in the order
    given) that exports it. The other packages list it as a re-export.

    Args:
        packages: Public packages, in the order the reference lists them.

    Returns:
        The index used by the autosummary template and the cross-reference resolver.
    """
    exported: list[tuple[str, str, object]] = []
    for package in packages:
        module = importlib.import_module(package)
        exported.extend((package, name, getattr(module, name)) for name in module.__all__)

    candidates: dict[int, list[tuple[str, str]]] = {}
    for package, name, obj in exported:
        if _defined_at(obj) is not None:
            candidates.setdefault(id(obj), []).append((package, name))
    owners: dict[int, str] = {}
    for package, name, obj in exported:
        if id(obj) in owners or id(obj) not in candidates:
            continue
        home = str(getattr(obj, "__module__", ""))
        defining = [
            (pkg, nm)
            for pkg, nm in candidates[id(obj)]
            if home == pkg or home.startswith(pkg + ".")
        ]
        pkg, nm = max(defining, key=lambda c: len(c[0])) if defining else (package, name)
        owners[id(obj)] = f"{pkg}.{nm}"

    entries: dict[str, list[ApiEntry]] = {package: [] for package in packages}
    canonical: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for package, name, obj in exported:
        public = f"{package}.{name}"
        owner = owners.get(id(obj), public)
        entries[package].append(
            ApiEntry(
                name=name,
                kind=_kind(obj),
                owner=owner,
                reexport=owner != public,
                long_value=len(repr(obj)) > VALUE_LIMIT,
            )
        )
        aliases[public] = owner
        defined = _defined_at(obj)
        if defined is not None:
            canonical.setdefault(defined, owner)
    return ApiIndex(entries=entries, canonical=canonical, aliases=aliases)


def missing_api_entries(index: ApiIndex, documented: Iterable[str]) -> list[str]:
    """List the exported names whose documenting entry is missing.

    Args:
        index: Where each public name is documented (:func:`api_index`).
        documented: Fully qualified names registered in the Python domain.

    Returns:
        The exported names without an entry, sorted.
    """
    known = set(documented)
    return sorted(name for name, owner in index.aliases.items() if owner not in known)


def _check_docstring(
    app: Sphinx,
    what: str,
    name: str,
    obj: object,
    options: Options,
    lines: list[str],
) -> None:
    if name.rsplit(".", 1)[-1].startswith("_"):
        return  # __init__ and friends: documented on the class (ruff D105/D107)
    if what == "data":
        _document_constant(name, obj, lines)
        return
    if what in {"module", "class", "exception", "function", "method", "property"} and not any(
        line.strip() for line in lines
    ):
        logger.warning("public object %s has no docstring", name, type="fracm", subtype="docstring")


def constant_doc(name: str) -> list[str]:
    """Find the ``#:`` doc comment of a constant re-exported by a package.

    Args:
        name: Public name such as ``fracm.clients.REDIRECT_CODES``.

    Returns:
        The comment lines from the module of the package that assigns the constant, or an empty
        list when there is none.
    """
    package_name, _, attribute = name.rpartition(".")
    package = importlib.import_module(package_name)
    modules = [package_name]
    if hasattr(package, "__path__"):
        modules += [
            info.name for info in pkgutil.walk_packages(package.__path__, package_name + ".")
        ]
    for module in modules:
        try:
            docs = ModuleAnalyzer.for_module(module).find_attr_docs()
        except PycodeError:  # pragma: no cover - every fracm module has source
            continue
        if ("", attribute) in docs:
            return [line for line in docs["", attribute] if line.strip()]
    return []


def _document_constant(name: str, obj: object, lines: list[str]) -> None:
    """Replace a constant's inherited type docstring by its own ``#:`` comment."""
    inherited = inspect.getdoc(type(obj)) or ""
    own = "\n".join(lines).strip()
    if own and own != inherited.strip() and not inspect.isclass(obj):
        return
    lines[:] = constant_doc(name)
    if not lines and not _is_alias(obj):
        logger.warning(
            "public constant %s has no #: doc comment", name, type="fracm", subtype="docstring"
        )


def _is_alias(obj: object) -> bool:
    # ``X | Y`` is a ``types.UnionType`` (no ``__origin__``) before Python 3.14.
    return (
        isinstance(obj, types.UnionType)
        or getattr(obj, "__origin__", None) is not None
        or type(obj).__module__ == "typing"
    )


def _check_api(app: Sphinx, env: BuildEnvironment) -> None:
    packages: Sequence[str] = app.config.fracm_api_packages
    if not packages:
        return
    index = api_index(packages)
    documented = [name for name, *_ in env.domains["py"].get_objects()]
    missing = missing_api_entries(index, documented)
    total = len(index.aliases)
    for name in missing:
        logger.warning("%s is exported in __all__ but has no reference entry", name)
    logger.info("api coverage: %d/%d public names documented", total - len(missing), total)


def _resolve(
    app: Sphinx, env: BuildEnvironment, node: pending_xref, contnode: nodes.TextElement
) -> nodes.Element | None:
    """Resolve Python references to fracm objects by the public name that documents them.

    Signatures name objects by their defining module (``fracm.scopes.model.Scope``) or, when an
    annotation could not be evaluated, by a bare name (``datetime``). Both are mapped to the
    public entry or to the standard-library/third-party inventory. On generated API pages a
    reference to an internal type that has no public entry is shown as plain text.
    """
    if node.get("refdomain") != "py":
        return None
    target: str = node["reftarget"]
    index: ApiIndex | None = getattr(env, "fracm_api_index", None)
    if index is None:
        index = api_index(app.config.fracm_api_packages)
        env.fracm_api_index = index  # type: ignore[attr-defined]  # cached per build
    public = index.aliases.get(target) or _by_prefix(index.canonical, target)
    if public is None and "." not in target:
        public = _by_suffix(index, target)
    if public is not None and public != target:
        retry = node.deepcopy()
        retry["reftarget"] = public
        resolved = env.domains["py"].resolve_xref(
            env, node["refdoc"], app.builder, node["reftype"], public, retry, contnode
        )
        if resolved is not None:
            return resolved
    if target in BARE_TYPES:
        retry = node.deepcopy()
        retry["reftarget"] = BARE_TYPES[target]
        resolved = intersphinx.missing_reference(app, env, retry, contnode)
        if resolved is not None:
            return resolved
    if node["refdoc"].startswith(API_PAGES) and (target.startswith("fracm.") or "." not in target):
        return contnode  # an internal type in a signature: text, not a broken link
    return None


def _by_prefix(canonical: dict[str, str], target: str) -> str | None:
    candidates = [path for path in canonical if target == path or target.startswith(path + ".")]
    if not candidates:
        return None
    path = max(candidates, key=len)
    return canonical[path] + target[len(path) :]


def _by_suffix(index: ApiIndex, name: str) -> str | None:
    owners = {owner for public, owner in index.aliases.items() if public.rsplit(".", 1)[1] == name}
    return owners.pop() if len(owners) == 1 else None


def _report(app: Sphinx, exception: BaseException | None) -> None:
    if exception is None:
        fragments = _state(app.env).fragments
        logger.info("fragments: %d %s", len(fragments), sorted(fragments))


def setup(app: Sphinx) -> ExtensionMetadata:
    """Register the checks."""
    app.setup_extension("sphinx.ext.autodoc")
    app.add_config_value("fracm_api_packages", [], "env", types=frozenset({list, tuple}))
    app.connect("doctree-read", _check_page)
    app.connect("env-purge-doc", _purge)
    app.connect("env-merge-info", _merge)
    app.connect("autodoc-process-docstring", _check_docstring)
    app.connect("env-check-consistency", _check_api)
    app.connect("missing-reference", _resolve, priority=400)
    app.connect("build-finished", _report)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}
