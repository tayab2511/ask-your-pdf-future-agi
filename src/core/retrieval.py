import math
import re
from collections import Counter
from dataclasses import dataclass


PAGE_REFERENCE = re.compile(
    r"\b(?:pages?|pg\.?)\s*#?\s*(\d{1,4}(?:(?:\s*(?:[-–—,]|and|to|&)\s*|\s+)"
    r"(?:page\s+)?\d{1,4})*)", re.I,
)
CONFIRMATION = re.compile(
    r"(?:^\s*(?:can you confirm|please confirm|is it true)\s+(?:that\s+)?(?P<direct>[^?]+)\s*\?\s*"
    r"|^\s*(?P<tagged>[^?]+?)\s*,?\s+(?:correct|right|is that true|is that correct)\s*\?\s*)"
    r"(?:explain(?:\s+(?:using|with)\s+(?:the\s+)?(?:pdf\s+)?evidence)?[.!]?\s*)?$",
    re.I,
)
ASSIGNMENT = re.compile(r"(?P<subject>[^?\n]{3,120}?)\s+(?:is|are|was|were)\s+[^?\n]+", re.I)
INVERTED_VALUE = re.compile(
    r"(?i:is|are|was|were)\s+(?P<subject>[^?\n]{3,120}?)\s+"
    r'(?:\d[^?\n]*|["“][^"”\n]+["”]|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\s*\?',
)
VERSION_SCOPE = re.compile(r"\b(current|approved|latest|active|in force)\b", re.I)
PREMISE_QUANTITY = re.compile(
    r"\bwhy\s+(?:is|was|are|were)\s+(?P<subject>[^?.]{2,100}?)\s+"
    r"(?P<value>\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)"
    r"\s+(?:minutes?|hours?|days?|weeks?|months?|years?|items?|units?)\s*\??$",
    re.I,
)


STOP_WORDS = set(
    "a an and are about as at be by can could did do does explain for from how i in is it "
    "me mentioned of on or pdf please say should tell than that the their these this to "
    "use using was were what when where which who why will with would you your".split()
)

SCOPE_WORDS = set(
    "compare contrast comparison differences summarize summarise summary overview findings main key points "
    "themes conclusions conclusion content entire whole document documents pdf pdfs report reports selected section sections "
    "chapter chapters pages page both all each across shown describe contain contains".split()
)


def topic_terms(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold())) - STOP_WORDS - SCOPE_WORDS


def verification_subject(question: str) -> str | None:
    """Identify a stated value to verify without treating it as a search term."""
    scoped = PAGE_REFERENCE.sub("", question)
    scoped = re.sub(r'\b(?:on|in|from)\s+section\s+["“][^"”]+["”]', "", scoped, flags=re.I)
    scoped = re.sub(r"\b(?:on|in|from)\s*(?=[,?]|$)", "", scoped).strip()
    confirmation = CONFIRMATION.fullmatch(scoped)
    if confirmation:
        assertion = confirmation["direct"] or confirmation["tagged"]
        match = ASSIGNMENT.fullmatch(assertion.strip())
    else:
        match = INVERTED_VALUE.fullmatch(scoped)
    if match and topic_terms(subject := match["subject"].strip()):
        return subject
    return None


def version_verification(subject: str | None) -> bool:
    return bool(subject and VERSION_SCOPE.search(subject))


def version_topic(subject: str) -> str:
    return " ".join(VERSION_SCOPE.sub("", subject).split())


def generic_document_comparison(question: str) -> bool:
    return not topic_terms(question)


def exact_lexical_match(terms, text):
    if not terms:
        return False
    available = set(re.findall(r"\w+", text.casefold()))
    hits = terms & available
    # One distinctive identifier can be sufficient; common single-word hits cannot rescue
    # a multi-term question. Require any explicitly requested numeric tokens as well.
    return bool(hits) and len(hits) >= min(len(terms), max(2, math.ceil(len(terms) * 0.65))) and all(
        term in hits for term in terms if term.isdecimal()
    )


def lexical_scores(question: str, texts: list[str]) -> dict[int, float]:
    words = set(re.findall(r"\w+", question.lower())) - STOP_WORDS
    terms = [set(re.findall(r"\w+", text.lower())) & words for text in texts]
    frequencies = Counter(word for matches in terms for word in matches)
    return {
        index: sum(math.log1p(len(texts) / frequencies[word]) for word in sorted(matches))
        for index, matches in enumerate(terms) if matches
    }


def rank_chunks(question: str, texts: list[str], semantic_order: list[int], *, lexical=None) -> list[int]:
    if lexical is None:
        lexical = lexical_scores(question, texts)
    scores = {position: 1 / (12 + rank) for rank, position in enumerate(semantic_order)}
    for rank, position in enumerate(sorted(lexical, key=lexical.get, reverse=True)):
        scores[position] += 1 / (12 + rank)
    return sorted(scores, key=scores.get, reverse=True)


@dataclass(frozen=True)
class SearchPlan:
    queries: list[str]
    broad: bool
    limit: int
    pages: tuple[int, ...] = ()
    comparison: bool = False
    kind: str = "factual"
    section: str = ""
    scope_overview: bool = False


def referenced_pages(text: str) -> tuple[int, ...]:
    pages = set()
    for match in PAGE_REFERENCE.finditer(text):
        expression = match[1]
        for item in re.split(r"\s*(?:,|\band\b|&)\s*", expression, flags=re.I):
            numbers = list(map(int, re.findall(r"\d+", item)))
            if len(numbers) == 2 and re.search(r"[-–—]|\bto\b", item, re.I):
                first, last = sorted(numbers)
                pages.update(range(first, min(last, first + 300) + 1))
            else:
                pages.update(numbers)
    return tuple(sorted(pages))


def plan_search(question: str) -> SearchPlan:
    pages = referenced_pages(question)
    comparison = bool(re.search(r"\b(compare|comparison|contrast|versus|vs\.?|"
                                r"similarities|differences?|differ|disagree|conflict|contradict)\b",
                                question, re.I))
    broad = bool(re.search(
        r"\b(summar(?:y|ize|ise)|overview|"
        r"(?:entire|whole|across the) (?:pdf|document|report)|"
        r"main (?:findings|themes|points|conclusions?)|all (?:sections|chapters)|"
        r"trends?|how (?:has|did) .+ change)\b",
        question, re.I,
    ))
    query_text = PAGE_REFERENCE.sub("", question).strip(" .?,") if pages else question
    query_text = query_text or question
    section_match = re.search(r'\bsection\s+["“]([^"”]{1,100})["”]', question, re.I)
    section = section_match[1].casefold().strip() if section_match else ""
    scope_query = query_text
    if section_match:
        scope_query = scope_query.replace(section_match[0], "")
    scope_overview = (
        bool(pages or section or broad) and not topic_terms(scope_query)
        or broad and bool(re.search(r"\b(?:summari[sz]e|summary|overview|main findings)\b", question, re.I))
        and bool(re.search(r"\b(?:whole|entire|all sections|all chapters)\b", question, re.I))
    )
    facets = [part.strip() for part in re.split(
        r"\s+(?:and|versus|vs\.?)\s+|[;,?]\s+(?=[A-Za-z])", query_text, flags=re.I,
    ) if part.strip()]
    subject = verification_subject(question)
    queries = [query_text]
    for facet in facets[:4]:
        facet = re.sub(r"^(?:compare|contrast|explain|summari[sz]e|describe)\s+", "", facet.strip(), flags=re.I)
        if len(facets) > 1 and re.search(r"\w{2,}", facet) and facet not in queries:
            queries.append(facet)
    keywords = " ".join(word for word in re.findall(r"\w+", question.lower()) if word not in STOP_WORDS)
    if broad and len(keywords.split()) >= 2 and keywords.casefold() != question.casefold():
        queries.append(keywords)
    if subject:
        # Keep the same budget and eligibility rules. Search for the subject
        # without the alleged value or generic requests to explain.
        queries = [subject]
        if version_verification(subject):
            queries.append(f"{version_topic(subject)} revision effective replacement")
    elif premise := PREMISE_QUANTITY.fullmatch(query_text.strip()):
        queries.insert(0, premise["subject"])
    queries = list(dict.fromkeys(queries))
    if pages:
        kind = "page"
    elif section:
        kind = "section"
    elif broad:
        kind = "summary" if re.search(r"\bsummar", question, re.I) else "document_analysis"
    elif comparison:
        kind = "comparison"
    elif subject:
        kind = "verification"
    elif len(queries) > 1:
        kind = "multi_hop"
    elif re.match(r"\s*(?:define|what (?:is|does))\b", question, re.I):
        kind = "definition"
    elif re.search(r"\b(?:code|query|calculate|formula|implement|debug)\b", question, re.I):
        kind = "technical"
    else:
        kind = "factual"
    return SearchPlan(queries, broad, 12 if broad or comparison or len(queries) > 1 else 6,
                      pages, comparison, kind, section, scope_overview)


def estimated_tokens(text: str) -> int:
    # Conservative local estimate for admission; benchmark uses Gemini's actual counters.
    return max(math.ceil(len(text.encode("utf-8")) / 3), len(re.findall(r"\w+|[^\w\s]", text))) + 40


def distinct_positions(ranked, chunks, limit):
    selected = []
    seen = set()
    page_terms = {}
    for position in ranked:
        chunk = chunks[position]
        fingerprint = " ".join(chunk["text"].split())
        if (chunk["page"], fingerprint) in seen:
            continue
        # Suppress near-duplicates on a page without merging evidence across page boundaries.
        previous = page_terms.setdefault(chunk["page"], [])
        if any(fingerprint in other and len(fingerprint) >= 0.85 * len(other) for other in previous):
            continue
        seen.add((chunk["page"], fingerprint))
        previous.append(fingerprint)
        selected.append(position)
        if len(selected) == limit:
            break
    return selected
