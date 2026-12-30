import re

from pydantic import ValidationError

from .calculation import verify_calculation
from .schemas import EvidenceReview, EvidenceSelection, GroundedSelection


def _quote_matches(item, by_id):
    source = by_id.get(item.source_id)
    return source is not None and bool(item.quote.strip()) and item.quote in source.excerpt


def sources_for(quotes, passages):
    by_id = {source.id: source for source in passages}
    return [by_id[source_id] for source_id in dict.fromkeys(item.source_id for item in quotes)]


def validated_quotes(answer, passages):
    try:
        selection = EvidenceSelection.model_validate_json(answer)
    except ValidationError:
        return [], []
    by_id = {source.id: source for source in passages}
    if any(not _quote_matches(item, by_id) for item in selection.quotes):
        return [], []
    quotes = list({(item.source_id, item.quote): item for item in selection.quotes}.values())
    return quotes, sources_for(quotes, passages)


def grounded_candidates(answer, passages):
    try:
        selection = GroundedSelection.model_validate_json(answer)
    except ValidationError:
        return []
    by_id = {source.id: source for source in passages}
    candidates = []
    for item in selection.claims:
        text = item.text.strip()
        if (not text or re.search(r"\[\s*\d|\b(?:pages?|pg\.)\s*#?\d", text, re.I)
                or any(not _quote_matches(quote, by_id) for quote in item.evidence)):
            continue
        if item.kind == "conflict" and len({quote.source_id for quote in item.evidence}) < 2:
            continue
        if item.kind == "calculation":
            # The model proposes an operation but cannot supply the displayed result.
            if not item.expression or re.search(r"\d", text):
                continue
            try:
                result = verify_calculation(item.expression, [quote.quote for quote in item.evidence])
            except ValueError:
                continue
            text = f"Calculation: {text} `{item.expression.strip()} = {result}`"
        elif item.expression:
            continue
        elif item.kind in {"inference", "conflict"}:
            text = f"{item.kind.capitalize()}: {text}"
        candidates.append((item, text))
    return candidates


def approved_indices(answer, count):
    try:
        review = EvidenceReview.model_validate_json(answer)
    except ValidationError:
        return set()
    approved = set(review.approved)
    return approved if all(0 <= index < count for index in approved) else set()
