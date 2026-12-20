"""Section, figure and table numbering, ``{ref:label}`` cross-references and ``{cite:key}`` IEEE citations.

Shared by :class:`~svgflow.Presentation`, :class:`~svgflow.Slide`,
:class:`~svgflow.Figure` and :class:`~svgflow.HtmlReport` so numbering modes
(``"flat"``, ``"section"``, or ``False``), ``{ref:...}`` cross-references, and
``{cite:...}`` numbered references behave consistently across SVG slides,
multi-page PDF exports and HTML reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import re
from typing import Any, Callable, Literal, TypeAlias

NumberingMode: TypeAlias = Literal["flat", "section"] | bool
CaptionPosition: TypeAlias = Literal["top", "bottom"]

REF_PATTERN = re.compile(r"\{ref:([A-Za-z0-9_.:-]+)\}")
CITE_PATTERN = re.compile(r"\{cite:([A-Za-z0-9_.,:\s-]+)\}")
_KEY_RE = re.compile(r"[A-Za-z0-9_.:-]+")
_UNSAFE_URL_SCHEME = re.compile(r"^\s*(javascript|vbscript|data):", re.IGNORECASE)


def validate_reference_url(url: str | None) -> str | None:
    """Validate and clean an optional reference URL, rejecting unsafe script/data schemes."""
    if url is None:
        return None
    clean = str(url).strip()
    if not clean:
        return None
    if any(ch in clean for ch in ("\r", "\n", "\x00")) or _UNSAFE_URL_SCHEME.match(clean):
        raise ValueError(f"invalid or unsafe reference URL {url!r}")
    return clean


def format_url_label(url: str, max_len: int = 52) -> str:
    """Return a compact, human-readable label for a reference URL."""
    disp = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE).rstrip("/")
    if not disp:
        disp = url.strip()
    if len(disp) > max_len:
        return disp[: max_len - 1].rstrip("/") + "\u2026"
    return disp


class BibEntry:
    """One bibliographic or external reference entry cited via ``{cite:key}``."""

    def __init__(self, key: str, text: str, url: str | None = None) -> None:
        """Store a reference key, display citation text, optional URL and resolved targets."""
        self.key = key
        self.text = text
        self.url = validate_reference_url(url)
        self.number: int | None = None
        self.anchor_id: str | None = None
        self.slide_index: int | None = None
        self.tab_index: int | None = None

    @property
    def tooltip_text(self) -> str:
        """Return hover preview text combining the reference description and optional URL."""
        return f"{self.text}\n{self.url}" if self.url else self.text


def normalize_numbering_mode(mode: NumberingMode) -> Literal["flat", "section"] | bool:
    """Validate and normalize ``numbering`` (``True`` aliases ``"flat"``)."""
    if mode is True or mode == "flat":
        return "flat"
    if mode == "section":
        return "section"
    if mode is False:
        return False
    raise ValueError(f"invalid numbering mode {mode!r}; choose 'flat', 'section' or False")


class RefEntry:
    """Metadata recorded for one ``label=...`` target (section, figure or table)."""

    def __init__(
        self,
        label: str,
        kind: Literal["section", "figure", "table", "equation"],
        number: str | None,
        display: str,
        title: str = "",
        slide_index: int | None = None,
        tab_index: int | None = None,
        anchor_id: str | None = None,
    ) -> None:
        """Store reference display text and optional slide/HTML navigation targets."""
        self.label = label
        self.kind = kind
        self.number = number
        self.display = display
        self.title = title
        self.slide_index = slide_index
        self.tab_index = tab_index
        self.anchor_id = anchor_id


class SectionRecord:
    """One section or subsection entry tracked for numbering and presentation TOCs."""

    def __init__(
        self,
        level: int,
        number: str | None,
        title: str,
        subtitle: str | None = None,
        slide_index: int | None = None,
        anchor_id: str | None = None,
        label: str | None = None,
        section_num: int = 0,
    ) -> None:
        """Store section hierarchy level, formatted number, title and target location."""
        self.level = level
        self.number = number
        self.title = title
        self.subtitle = subtitle
        self.slide_index = slide_index
        self.anchor_id = anchor_id
        self.label = label
        self.section_num = section_num


class RefBook:
    """Counter and cross-reference registry for sections, figures and tables."""

    def __init__(self, mode: NumberingMode = "flat") -> None:
        """Initialize counters under ``mode`` (``'flat'``, ``'section'`` or ``False``)."""
        self.mode = normalize_numbering_mode(mode)
        self._sec = [0, 0, 0]
        self._flat_counts = {"figure": 0, "table": 0, "equation": 0}
        self._sec_counts = {"figure": 0, "table": 0, "equation": 0}
        self.sections: list[SectionRecord] = []
        self.labels: dict[str, RefEntry] = {}
        self.bibliography: dict[str, BibEntry] = {}

    @property
    def current_section_number(self) -> int:
        """Return the 1-based top-level section index, or ``0`` before any section."""
        return self._sec[0]

    def register_label(self, entry: RefEntry) -> None:
        """Register ``entry`` under ``entry.label``, rejecting empty or duplicate labels."""
        lbl = entry.label.strip()
        if not lbl or not re.fullmatch(r"[A-Za-z0-9_.:-]+", lbl):
            raise ValueError(
                f"invalid label {entry.label!r}; use letters, digits, '_', '.', ':' or '-'"
            )
        if lbl in self.labels:
            raise ValueError(f"duplicate reference label {lbl!r}")
        entry.label = lbl
        self.labels[lbl] = entry

    def add_section(
        self,
        title: str,
        *,
        level: int = 1,
        subtitle: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        slide_index: int | None = None,
        anchor_id: str | None = None,
    ) -> SectionRecord:
        """Advance section counters, optionally register ``label``, and return the record."""
        if level not in (1, 2, 3):
            raise ValueError("section level must be 1, 2 or 3")
        use_num = (self.mode is not False) if numbered is None else bool(numbered)
        num_str: str | None = None
        if use_num:
            if level == 1:
                self._sec[0] += 1
                self._sec[1] = 0
                self._sec[2] = 0
                self._sec_counts = {"figure": 0, "table": 0, "equation": 0}
                num_str = str(self._sec[0])
            elif level == 2:
                if self._sec[0] == 0:
                    self._sec[0] = 1
                self._sec[1] += 1
                self._sec[2] = 0
                num_str = f"{self._sec[0]}.{self._sec[1]}"
            else:
                if self._sec[0] == 0:
                    self._sec[0] = 1
                if self._sec[1] == 0:
                    self._sec[1] = 1
                self._sec[2] += 1
                num_str = f"{self._sec[0]}.{self._sec[1]}.{self._sec[2]}"
        elif level == 1:
            self._sec[0] += 1
            self._sec[1] = 0
            self._sec[2] = 0
            self._sec_counts = {"figure": 0, "table": 0, "equation": 0}

        rec = SectionRecord(
            level=level,
            number=num_str,
            title=title,
            subtitle=subtitle,
            slide_index=slide_index,
            anchor_id=anchor_id,
            label=label,
            section_num=self._sec[0],
        )
        self.sections.append(rec)
        if label is not None:
            disp = f"Section {num_str}" if num_str is not None else title
            self.register_label(
                RefEntry(
                    label=label,
                    kind="section",
                    number=num_str,
                    display=disp,
                    title=title,
                    slide_index=slide_index,
                    anchor_id=anchor_id,
                )
            )
        return rec

    def bind_pending_sections(self, slide_index: int) -> None:
        """Point any sections created prior to this slide without a target at ``slide_index``."""
        for rec in self.sections:
            if rec.slide_index is None:
                rec.slide_index = slide_index
                if rec.label and rec.label in self.labels and self.labels[rec.label].slide_index is None:
                    self.labels[rec.label].slide_index = slide_index

    def allocate(
        self,
        kind: Literal["figure", "table", "equation"],
        caption: str | None = None,
        *,
        label: str | None = None,
        numbered: bool | None = None,
        slide_index: int | None = None,
        tab_index: int | None = None,
        anchor_id: str | None = None,
    ) -> tuple[str | None, str | None, str | None]:
        """Allocate a ``Figure``, ``Table`` or ``Equation`` number when captioned, labeled or explicitly numbered.

        Returns ``(number_str, caption_prefix, ref_display)``. When no caption,
        label or ``numbered=True`` is supplied, returns ``(None, None, None)``
        without advancing any counter.
        """
        if caption is None and label is None and numbered is not True:
            return None, None, None
        word = {"figure": "Figure", "table": "Table", "equation": "Equation"}[kind]
        use_num = (self.mode is not False) if numbered is None else bool(numbered)
        num_str: str | None = None
        if use_num:
            if self.mode == "section" and self._sec[0] > 0:
                self._sec_counts[kind] += 1
                num_str = f"{self._sec[0]}.{self._sec_counts[kind]}"
            else:
                self._flat_counts[kind] += 1
                num_str = str(self._flat_counts[kind])
            display = f"{word} {num_str}"
            prefix: str | None = f"{display}:" if caption else display
        else:
            display = caption or word
            prefix = None

        if label is not None:
            self.register_label(
                RefEntry(
                    label=label,
                    kind=kind,
                    number=num_str,
                    display=display,
                    title=caption or "",
                    slide_index=slide_index,
                    tab_index=tab_index,
                    anchor_id=anchor_id,
                )
            )
        return num_str, prefix, display

    def ref_token_or_text(self, label: str, *, allow_forward: bool = True) -> str:
        """Return resolved display text if ``label`` exists, or a ``{ref:label}`` token."""
        if label in self.labels:
            return self.labels[label].display
        if not allow_forward:
            raise KeyError(f"unknown reference label {label!r}")
        if not label.strip() or not re.fullmatch(r"[A-Za-z0-9_.:-]+", label.strip()):
            raise ValueError(
                f"invalid label {label!r}; use letters, digits, '_', '.', ':' or '-'"
            )
        return f"{{ref:{label.strip()}}}"

    def resolve_string(
        self,
        text: str,
        *,
        strict: bool = True,
        formatter: Callable[[RefEntry], str] | None = None,
    ) -> str:
        """Replace ``{ref:label}`` tokens in ``text`` using registered labels."""
        if "{ref:" not in text:
            return text

        def _sub(match: re.Match[str]) -> str:
            """Substitute one ``{ref:label}`` occurrence."""
            key = match.group(1)
            entry = self.labels.get(key)
            if entry is None:
                if strict:
                    raise KeyError(f"unknown reference label {key!r}")
                return match.group(0)
            return formatter(entry) if formatter is not None else entry.display

        return REF_PATTERN.sub(_sub, text)

    @staticmethod
    def parse_cite_keys(raw: str) -> list[str]:
        """Parse and validate a comma-separated list of citation keys from ``{cite:...}``."""
        keys = [part.strip() for part in raw.split(",") if part.strip()]
        if not keys:
            raise ValueError(f"empty citation key list in {{cite:{raw}}}")
        for k in keys:
            if not _KEY_RE.fullmatch(k):
                raise ValueError(
                    f"invalid citation key {k!r}; use letters, digits, '_', '.', ':' or '-'"
                )
        return keys

    def add_reference(self, key: str, text: str, *, url: str | None = None) -> BibEntry:
        """Register one reference entry under ``key`` with plain ``text`` and optional ``url``."""
        clean_key = str(key).strip()
        if not clean_key or not _KEY_RE.fullmatch(clean_key):
            raise ValueError(
                f"invalid reference key {key!r}; use letters, digits, '_', '.', ':' or '-'"
            )
        if clean_key in self.bibliography:
            raise ValueError(f"duplicate reference key {clean_key!r}")
        clean_text = " ".join(str(text).split())
        if not clean_text:
            raise ValueError(f"reference {clean_key!r} text must be non-empty")
        entry = BibEntry(clean_key, clean_text, url=url)
        self.bibliography[clean_key] = entry
        return entry

    def add_references(self, entries: Mapping[str, Any] | Iterable[Any]) -> list[BibEntry]:
        """Register multiple references from a mapping or iterable of tuples/dicts/strings.

        Accepted forms:

        * ``{"key": "Citation text", "key2": ("Citation text", "https://..."), "key3": {"text": "...", "url": "..."}}``
        * ``[("key", "Citation text"), ("key2", "Citation text", "https://...")]``
        * ``[{"key": "k", "text": "...", "url": "..."}]``
        * ``["Citation text 1", "Citation text 2"]`` (auto-keyed as ``"1"``, ``"2"``, ...)
        """
        added: list[BibEntry] = []
        if isinstance(entries, Mapping):
            for k, val in entries.items():
                if isinstance(val, tuple):
                    if len(val) == 1:
                        txt, u = val[0], None
                    elif len(val) == 2:
                        txt, u = val
                    else:
                        raise ValueError(f"reference tuple for {k!r} must be (text,) or (text, url)")
                    added.append(self.add_reference(str(k), str(txt), url=None if u is None else str(u)))
                elif isinstance(val, Mapping):
                    if "text" not in val:
                        raise ValueError(f"reference dict for {k!r} must contain 'text'")
                    u = val.get("url")
                    added.append(self.add_reference(str(k), str(val["text"]), url=None if u is None else str(u)))
                else:
                    added.append(self.add_reference(str(k), str(val)))
            return added

        if isinstance(entries, (str, bytes)) or not isinstance(entries, Iterable):
            raise TypeError("references must be a mapping or an iterable of reference entries")

        for idx, item in enumerate(entries, start=len(self.bibliography) + 1):
            if isinstance(item, str):
                auto_k = str(idx)
                while auto_k in self.bibliography:
                    idx += 1
                    auto_k = str(idx)
                added.append(self.add_reference(auto_k, item))
            elif isinstance(item, tuple):
                if len(item) == 2:
                    k, txt, u = item[0], item[1], None
                elif len(item) == 3:
                    k, txt, u = item
                else:
                    raise ValueError("reference tuple items must be (key, text) or (key, text, url)")
                added.append(self.add_reference(str(k), str(txt), url=None if u is None else str(u)))
            elif isinstance(item, Mapping):
                if "key" not in item or "text" not in item:
                    raise ValueError("reference dict items must contain 'key' and 'text'")
                u = item.get("url")
                added.append(self.add_reference(str(item["key"]), str(item["text"]), url=None if u is None else str(u)))
            else:
                raise TypeError(f"unsupported reference entry type {type(item).__name__}")
        return added

    def cite_token(self, keys: str | Sequence[str]) -> str:
        """Validate ``keys`` and return a ``'{cite:...}'`` placeholder token."""
        if isinstance(keys, str):
            parsed = self.parse_cite_keys(keys)
        else:
            parsed = []
            for item in keys:
                parsed.extend(self.parse_cite_keys(str(item)))
            if not parsed:
                raise ValueError("cite() requires at least one citation key")
        return "{cite:" + ", ".join(parsed) + "}"

    def assign_citation_numbers(self, texts: Iterable[str], *, strict: bool = True) -> list[BibEntry]:
        """Assign 1-based IEEE citation numbers in order of first appearance across ``texts``.

        Any registered references not cited inline receive subsequent numbers in
        registration order so an explicit or auto-appended bibliography always
        lists every registered reference deterministically.
        """
        for entry in self.bibliography.values():
            entry.number = None
        ordered: list[BibEntry] = []
        for chunk in texts:
            if not chunk or "{cite:" not in chunk:
                continue
            for match in CITE_PATTERN.finditer(chunk):
                for key in self.parse_cite_keys(match.group(1)):
                    entry = self.bibliography.get(key)
                    if entry is None:
                        if strict:
                            raise KeyError(
                                f"unknown citation key {key!r}; register it with addReference() or addReferences()"
                            )
                        continue
                    if entry.number is None:
                        entry.number = len(ordered) + 1
                        ordered.append(entry)
        for entry in self.bibliography.values():
            if entry.number is None:
                entry.number = len(ordered) + 1
                ordered.append(entry)
        return ordered

    def resolve_citations(
        self,
        text: str,
        *,
        strict: bool = True,
        formatter: Callable[[list[BibEntry]], str] | None = None,
    ) -> str:
        """Replace ``{cite:k1, k2, ...}`` tokens in ``text`` with sorted IEEE ``[1, 2]`` markers."""
        if "{cite:" not in text:
            return text

        def _sub(match: re.Match[str]) -> str:
            """Substitute one ``{cite:...}`` occurrence."""
            keys = self.parse_cite_keys(match.group(1))
            entries: list[BibEntry] = []
            seen: set[str] = set()
            for k in keys:
                if k in seen:
                    continue
                seen.add(k)
                entry = self.bibliography.get(k)
                if entry is None:
                    if strict:
                        raise KeyError(
                            f"unknown citation key {k!r}; register it with addReference() or addReferences()"
                        )
                    return match.group(0)
                if entry.number is None:
                    entry.number = max((e.number or 0 for e in self.bibliography.values()), default=0) + 1
                entries.append(entry)
            entries.sort(key=lambda e: e.number or 0)
            if formatter is not None:
                return formatter(entries)
            return "[" + ", ".join(str(e.number) for e in entries) + "]"

        return CITE_PATTERN.sub(_sub, text)
