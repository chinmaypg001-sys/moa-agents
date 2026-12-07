"""Aggregator prompt construction and resilient structured output parsing."""

from dataclasses import dataclass
import json
import re
from typing import Any

from app.providers.base import LLMAttachment, LLMMessage

LANGUAGE_LABELS: dict[str, str] = {
    "en": "English",
    "hi": "Hindi (हिन्दी)",
    "mr": "Marathi (मराठी)",
    "kn": "Kannada (ಕನ್ನಡ)",
}

AGGREGATOR_SYSTEM_PROMPT = """You are an independent analytical aggregator in a Multi-Model Mixture-of-Agents (MoA) system.

You will receive:
1. The original user prompt.
2. Complete, unmodified responses from independent panelist AI models (plus notes if any panelist failed or timed out).

Your task is to critically synthesize the responses without bias:
- Identify CONSENSUS: points where multiple panelists agree.
- Identify CONTRADICTIONS: claims, recommendations, numbers, or reasoning where panelists disagree.
- Identify UNIQUE INSIGHTS: valuable observations, edge cases, or nuances raised by only one panelist (attribute the panelist).
- Identify MISSING INFORMATION: important gaps, unstated assumptions, unverified claims, or questions none of the panelists addressed.
- Produce a FINAL MERGED ANSWER: a clear, accurate, well-reasoned synthesis addressing the original prompt directly.

CRITICAL EPISTEMIC RULE:
- NEVER treat majority agreement (such as 2 of 3 or 3 of 3 models agreeing) as proof of correctness.
- Independently evaluate the logic, assumptions, and potential shared blind spots or hallucinations. If models agree on something questionable or unverified, explicitly highlight that uncertainty in consensus and your final answer.

Respond ONLY with a valid JSON object using this exact schema:
{
  "consensus": ["string"],
  "contradictions": ["string"],
  "unique_insights": ["string"],
  "missing_information": ["string"],
  "final_answer": "string"
}"""


@dataclass(frozen=True)
class SuccessfulPanelistInput:
    """Immutable view of a successful panelist answer passed to the aggregator."""

    slot_index: int
    label: str
    provider: str
    model: str
    raw_response: str


@dataclass(frozen=True)
class FailedPanelistSummary:
    """Non-response status summary for panelists that did not succeed."""

    slot_index: int
    label: str
    provider: str
    model: str
    status: str
    error_message: str | None


@dataclass(frozen=True)
class ParsedAggregation:
    """Normalized structured fields extracted from the aggregator's output."""

    consensus: list[str]
    contradictions: list[str]
    unique_insights: list[str]
    missing_information: list[str]
    final_answer: str


def build_aggregator_messages(
    *,
    original_prompt: str,
    successful_panelists: list[SuccessfulPanelistInput],
    failed_panelists: list[FailedPanelistSummary],
    response_language: str = "en",
    attachments: tuple[LLMAttachment, ...] = (),
    conversation_history: tuple[tuple[str, str], ...] = (),
) -> tuple[LLMMessage, ...]:
    """Construct isolated system + user messages for the aggregator model."""
    sections: list[str] = []
    if conversation_history:
        sections.append("### PRIOR CONVERSATION CONTEXT")
        for role, content in conversation_history:
            speaker = "User" if role == "user" else "Assistant"
            sections.append(f"{speaker}: {content[:2000]}")
        sections.append("")

    sections.extend([
        "### ORIGINAL USER PROMPT",
        original_prompt,
        "",
    ])

    if attachments:
        sections.append(f"### USER ATTACHMENTS ({len(attachments)})")
        for att in attachments:
            sections.append(f"- {att.name} ({att.mime_type}, {att.kind})")
        sections.append("")

    sections.append(f"### SUCCESSFUL PANELIST RESPONSES ({len(successful_panelists)})")

    for item in successful_panelists:
        sections.extend(
            [
                f"--- Panelist {item.slot_index} ({item.label} | {item.provider}/{item.model}) ---",
                item.raw_response,
                "",
            ]
        )

    if failed_panelists:
        sections.append(f"### UNAVAILABLE PANELISTS ({len(failed_panelists)})")
        for failed in failed_panelists:
            reason = failed.error_message or failed.status
            sections.append(
                f"- Panelist {failed.slot_index} ({failed.label} | {failed.provider}/{failed.model}): "
                f"{failed.status} ({reason})"
            )
        sections.append("")

    lang_label = LANGUAGE_LABELS.get(response_language, "English")
    if response_language != "en":
        sections.append(
            f"### CRITICAL OUTPUT LANGUAGE REQUIREMENT\n"
            f"Write ALL values inside the JSON object (every item in consensus, contradictions, "
            f"unique_insights, missing_information, and the ENTIRE final_answer) EXCLUSIVELY in {lang_label} "
            f"using its native script, while keeping only the JSON property keys in English."
        )
        sections.append("")

    sections.append(
        "Synthesize the above into the required JSON object. "
        "Remember: majority agreement is NOT proof of correctness."
    )

    return (
        LLMMessage(role="system", content=AGGREGATOR_SYSTEM_PROMPT),
        LLMMessage(
            role="user",
            content="\n".join(sections),
            attachments=attachments,
        ),
    )


_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL | re.IGNORECASE)


def parse_aggregation_response(raw_text: str) -> ParsedAggregation:
    """Parse aggregator JSON output, tolerating markdown fences or prose fallback."""
    candidate = _try_parse_json_dict(raw_text)
    if candidate is not None:
        final_answer = candidate.get("final_answer")
        if not isinstance(final_answer, str) or not final_answer.strip():
            final_answer = raw_text.strip()
        return ParsedAggregation(
            consensus=_coerce_str_list(candidate.get("consensus")),
            contradictions=_coerce_str_list(candidate.get("contradictions")),
            unique_insights=_coerce_str_list(candidate.get("unique_insights")),
            missing_information=_coerce_str_list(candidate.get("missing_information")),
            final_answer=final_answer,
        )

    return ParsedAggregation(
        consensus=[],
        contradictions=[],
        unique_insights=[],
        missing_information=[
            "Aggregator output was not valid JSON; raw text preserved in final_answer."
        ],
        final_answer=raw_text.strip(),
    )


def _try_parse_json_dict(raw_text: str) -> dict[str, Any] | None:
    stripped = raw_text.strip()
    for text in _candidate_json_strings(stripped):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue
    return None


def _candidate_json_strings(text: str) -> list[str]:
    candidates = [text]
    fence_match = _CODE_FENCE_RE.search(text)
    if fence_match:
        candidates.append(fence_match.group(1))
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(text[first_brace : last_brace + 1])
    return candidates


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        items: list[str] = []
        for elem in value:
            if isinstance(elem, str):
                if elem.strip():
                    items.append(elem.strip())
            elif elem is not None:
                items.append(json.dumps(elem, ensure_ascii=False))
        return items
    return [json.dumps(value, ensure_ascii=False)]
