from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
import re
import statistics
from typing import Any

STUDY_MODES: tuple[str, ...] = (
    "reviewer",
    "summary",
    "topic_notes",
    "flashcards",
    "mcq",
    "identification",
    "enumeration",
    "true_false",
    "practice_exam",
)


def _try_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "").replace("$", "").replace("₱", "")
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def analyze_spreadsheet_data(tables: list[dict[str, Any]]) -> dict[str, Any]:
    """Perform deterministic local statistical & structural analysis on extracted tables."""
    if not tables:
        return {
            "table_count": 0,
            "tables": [],
            "summary": "No structured tables or spreadsheets were found in this document.",
        }

    analyzed_tables: list[dict[str, Any]] = []
    summary_lines: list[str] = []

    for table in tables:
        name = str(table.get("name") or "Sheet")
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = table.get("rows") or []
        col_count = len(headers)
        row_count = len(rows)

        columns_report: list[dict[str, Any]] = []
        for col_idx, col_name in enumerate(headers):
            values = [r[col_idx] if col_idx < len(r) else "" for r in rows]
            non_empty = [v for v in values if v is not None and str(v).strip() != ""]
            missing = row_count - len(non_empty)
            nums = [n for v in non_empty if (n := _try_float(v)) is not None]

            if non_empty and len(nums) == len(non_empty):
                col_type = "numeric"
                stats = {
                    "min": round(min(nums), 4),
                    "max": round(max(nums), 4),
                    "sum": round(sum(nums), 4),
                    "mean": round(statistics.mean(nums), 4),
                    "median": round(statistics.median(nums), 4),
                }
            else:
                col_type = "mixed" if nums else ("empty" if not non_empty else "text")
                top_values = [
                    {"value": val, "count": cnt}
                    for val, cnt in Counter(str(v) for v in non_empty).most_common(5)
                ]
                stats = {"top_values": top_values}

            columns_report.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "non_empty_count": len(non_empty),
                    "missing_count": missing,
                    "stats": stats,
                }
            )

        analyzed_tables.append(
            {
                "name": name,
                "row_count": row_count,
                "column_count": col_count,
                "columns": columns_report,
            }
        )
        summary_lines.append(
            f"Table '{name}': {row_count} rows across {col_count} columns ({', '.join(headers[:6])})."
        )

    return {
        "table_count": len(analyzed_tables),
        "tables": analyzed_tables,
        "summary": " ".join(summary_lines),
    }


@dataclass(frozen=True)
class StudyMaterialResult:
    """Grounded study/reviewer artifact separating source facts from AI explanations."""

    title: str
    mode: str
    generation_mode: str  # "ai_grounded" | "local_extractive"
    markdown: str
    structured_items: list[dict[str, Any]]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_key_sentences(text: str, limit: int = 12) -> list[str]:
    cleaned_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("--- ")
    ]
    sentences: list[str] = []
    for line in cleaned_lines:
        parts = re.split(r"(?<=[.!?])\s+", line)
        for p in parts:
            s = p.strip(" -*\t")
            if len(s) >= 18:
                sentences.append(s)
    deduped: list[str] = []
    seen: set[str] = set()
    for s in sentences:
        low = s.lower()
        if low not in seen:
            seen.add(low)
            deduped.append(s)
        if len(deduped) >= limit:
            break
    return deduped


def _local_extractive_study(title: str, extracted_text: str, mode: str) -> StudyMaterialResult:
    sentences = _extract_key_sentences(extracted_text, limit=12)
    warnings: list[str] = []
    if not sentences:
        warnings.append(
            "Insufficient selectable text in source document to build detailed questions."
        )
        return StudyMaterialResult(
            title=f"{title} — {mode.replace('_', ' ').title()}",
            mode=mode,
            generation_mode="local_extractive",
            markdown=f"# {title}\n\n> [Missing Content] No readable source text was extracted from this document.",
            structured_items=[],
            warnings=warnings,
        )

    lines = [
        f"# {title} ({mode.replace('_', ' ').title()})",
        "",
        "> **Generation Mode:** `local_extractive` (built directly from extracted document text without calling an external paid/unverified AI provider).",
        "",
        "## [Source-Derived] Key Points",
    ]
    structured: list[dict[str, Any]] = []

    for idx, sent in enumerate(sentences, start=1):
        lines.append(f"{idx}. [Source-Derived] {sent}")
        structured.append({"index": idx, "kind": "source_fact", "source_fact": sent})

    if mode in ("flashcards", "reviewer", "practice_exam"):
        lines.extend(["", "## [Source-Derived] Flashcards & Study Prompts"])
        for idx, sent in enumerate(sentences[:5], start=1):
            prompt = f"Explain the core concept from point {idx}: \"{sent[:70]}...\"" if len(sent) > 70 else f"Recall point {idx}."
            lines.append(f"- **Card {idx} Q:** {prompt}")
            lines.append(f"  - **A [Source-Derived]:** {sent}")
            structured.append({"index": idx, "kind": "flashcard", "question": prompt, "answer": sent})

    if mode in ("mcq", "identification", "enumeration", "true_false", "practice_exam"):
        lines.extend(["", "## Practice Questions & Answer Key"])
        for idx, sent in enumerate(sentences[:5], start=1):
            words = [w for w in re.findall(r"[A-Za-z0-9\-]{4,}", sent)]
            keyword = words[0] if words else "concept"
            blanked = re.sub(re.escape(keyword), "______", sent, count=1)
            lines.append(f"{idx}. **{mode.upper()}**: {blanked}")
            lines.append(f"   - **Answer [Source-Derived]:** `{keyword}`")
            structured.append(
                {
                    "index": idx,
                    "kind": mode,
                    "prompt": blanked,
                    "answer": keyword,
                    "source_reference": sent,
                }
            )

    return StudyMaterialResult(
        title=f"{title} — {mode.replace('_', ' ').title()}",
        mode=mode,
        generation_mode="local_extractive",
        markdown="\n".join(lines),
        structured_items=structured,
        warnings=warnings,
    )


def generate_study_materials(
    *,
    title: str,
    extracted_text: str,
    mode: str,
    ai_generator: Callable[[str], str] | None = None,
    confidential: bool = False,
    model_has_training_warning: bool = False,
) -> StudyMaterialResult:
    """Generate grounded academic reviewers/exams while protecting confidential documents."""
    normalized_mode = mode.strip().lower()
    if normalized_mode not in STUDY_MODES:
        raise ValueError(f"Unsupported study mode '{mode}'. Supported: {', '.join(STUDY_MODES)}.")

    if ai_generator is not None and confidential and model_has_training_warning:
        raise PermissionError(
            "Confidential documents cannot be sent to a model/tier whose terms permit training on user prompts."
        )

    if not extracted_text.strip() or ai_generator is None:
        return _local_extractive_study(title, extracted_text, normalized_mode)

    prompt = (
        f"Create a grounded '{normalized_mode}' academic study artifact titled '{title}'.\n"
        "Strict rules:\n"
        "1. Tag facts directly present in the source as [Source-Derived].\n"
        "2. Tag your own supplementary clarifications as [AI Explanation].\n"
        "3. Explicitly list any missing or unclear topics under [Missing / Unreadable Content].\n"
        "4. Include an Answer Key section if generating questions or practice exams.\n\n"
        f"Source Document Excerpt:\n{extracted_text[:12000]}"
    )
    ai_markdown = ai_generator(prompt).strip()
    if not ai_markdown:
        return _local_extractive_study(title, extracted_text, normalized_mode)

    return StudyMaterialResult(
        title=f"{title} — {normalized_mode.replace('_', ' ').title()}",
        mode=normalized_mode,
        generation_mode="ai_grounded",
        markdown=ai_markdown,
        structured_items=[{"kind": normalized_mode, "source_grounded": True}],
        warnings=[],
    )
