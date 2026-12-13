"""Section, figure and table numbering plus ``{ref:label}`` cross-references.

Shared by :class:`~svgflow.Presentation`, :class:`~svgflow.Slide`,
:class:`~svgflow.Figure` and :class:`~svgflow.HtmlReport` so numbering modes
(``"flat"``, ``"section"``, or ``False``) and ``{ref:...}`` references behave
consistently across SVG slides, multi-page PDF exports and HTML reports.
"""

from __future__ import annotations

import re
from typing import Callable, Literal, TypeAlias

NumberingMode: TypeAlias = Literal["flat", "section"] | bool
CaptionPosition: TypeAlias = Literal["top", "bottom"]

REF_PATTERN = re.compile(r"\{ref:([A-Za-z0-9_.:-]+)\}")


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
            self._sec_counts = {"figure": 0, "table": 0}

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
