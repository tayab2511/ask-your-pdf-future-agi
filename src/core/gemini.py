import json
import re
import urllib.error
import urllib.request

from src.prompt.grounding import (
    EVIDENCE_REVIEW_INSTRUCTIONS, GROUNDED_ANSWER_INSTRUCTIONS, PDF_ANSWER_INSTRUCTIONS,
    POLICY_VERSION_INSTRUCTIONS, VERIFICATION_REVIEW_INSTRUCTIONS,
)

from .retrieval import PREMISE_QUANTITY, verification_subject, version_topic, version_verification
from .schemas import EvidenceReview, EvidenceSelection, GroundedSelection, Source
from .metrics import add_metric

def _passage_payload(source: Source):
    payload = source.model_dump(mode="json", exclude_none=True)
    if source.kind == "text":
        del payload["kind"]
    # Avoid repeating headings already at the start of the text.
    if not source.section or source.excerpt.startswith(source.section):
        del payload["section"]
    return payload


def _compact_review(candidates):
    """Send repeated exact quote text once while preserving per-claim attribution."""
    seen = {}
    packed = []
    for candidate in candidates:
        item = {key: value for key, value in candidate.items() if key != "evidence" and value != ""}
        refs = []
        for evidence in candidate["evidence"]:
            key = evidence["source_id"], evidence["quote"]
            refs.append(seen.setdefault(key, len(seen)))
        packed.append({**item, "evidence": refs})
    evidence = [{"source_id": source, "quote": quote} for source, quote in seen]
    return packed, evidence


class GenerationUnavailable(RuntimeError):
    pass


class Gemini:
    def __init__(self, key: str, model: str, timeout: int = 45, *, gateway_key: str = "",
                 gateway_base_url: str = "https://gateway.futureagi.com/v1", gateway_model: str = ""):
        self.key = key
        self.model = model
        self.timeout = timeout
        self.gateway_key = gateway_key
        self.gateway_base_url = gateway_base_url.rstrip("/")
        self.gateway_model = gateway_model or model

    def answer(self, question: str, sources: list[Source]) -> str:
        if not sources:
            return '{"quotes": []}'
        # The review still receives the original question. Select against the neutral
        # value lookup so a quote-only proposer need not explain a false assumption.
        subject = verification_subject(question)
        instructions = PDF_ANSWER_INSTRUCTIONS
        if version_verification(subject):
            instructions += POLICY_VERSION_INSTRUCTIONS
        lookup = self._subject_lookup(subject) if subject else self._premise_lookup(question)
        return self._select(lookup or question, sources, instructions, EvidenceSelection)

    def ground(self, question: str, sources: list[Source]) -> str:
        if not sources:
            return '{"claims": []}'
        subject = verification_subject(question)
        instructions = GROUNDED_ANSWER_INSTRUCTIONS
        if version_verification(subject):
            instructions += POLICY_VERSION_INSTRUCTIONS
        if subject:
            return self._select(self._subject_lookup(subject), sources, instructions, GroundedSelection)
        return self._select(question, sources, instructions, GroundedSelection, lookup=self._premise_lookup(question))

    @staticmethod
    def _subject_lookup(subject):
        if version_verification(subject):
            return (f"What does the PDF establish as the governing value for {version_topic(subject)}? "
                    "Prioritize any explicit replacement and its stated effective date.")
        return f"What does the PDF state about {subject}?"

    @staticmethod
    def _premise_lookup(question):
        premise = PREMISE_QUANTITY.fullmatch(question.strip())
        return f"What value does the PDF state for {premise['subject']}?" if premise else None

    def review(self, question, candidates, sources):
        instructions = EVIDENCE_REVIEW_INSTRUCTIONS
        subject = verification_subject(question)
        if subject:
            question = self._subject_lookup(subject)
            instructions += VERIFICATION_REVIEW_INSTRUCTIONS
            if version_verification(subject):
                instructions += POLICY_VERSION_INSTRUCTIONS
        elif lookup := self._correction_lookup(question, candidates):
            question = lookup
        plain = {
            "question": question,
            "candidates": candidates,
            "passages": [_passage_payload(source) for source in sources],
        }
        packed, evidence = _compact_review(candidates)
        alternate = {**plain, "candidates": packed, "evidence_pool": evidence}
        lookup = " Candidate evidence integers are zero-based indices in evidence_pool, not source IDs."
        # Keep the most compact representation without dropping any surrounding source text.
        if len(json.dumps(alternate, ensure_ascii=False)) + len(lookup) < len(json.dumps(plain, ensure_ascii=False)):
            return self._generate(alternate, instructions + lookup, EvidenceReview, max_output_tokens=320)
        return self._generate(plain, instructions, EvidenceReview, max_output_tokens=320)

    def _correction_lookup(self, question, candidates):
        premise = PREMISE_QUANTITY.fullmatch(question.strip())
        if not premise or not candidates:
            return None
        subject = re.escape(premise["subject"])
        declarative = re.compile(
            rf"{subject}(?: period)?\s+(?:is|was|are|were)\s+(\d+(?:\.\d+)?)"
            r"\s+(?:minutes?|hours?|days?|weeks?|months?|years?|items?|units?)\.?",
            re.I,
        )
        numbers = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                   "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split()
        value = premise["value"].lower()
        asserted = numbers.index(value) if value in numbers else float(value)
        for candidate in candidates:
            if candidate["kind"] not in {"statement", "quote"} or len(candidate["evidence"]) != 1:
                return None
            quote = candidate["evidence"][0]["quote"].strip()
            actual = declarative.fullmatch(quote)
            if not actual or float(actual[1]) == asserted:
                return None
            if candidate.get("text", quote).strip().rstrip(".").casefold() != quote.rstrip(".").casefold():
                return None
        return self._premise_lookup(question)

    def _select(self, question, sources, instructions, schema, *, lookup=None):
        payload = {
            "question": question,
            "passages": [_passage_payload(source) for source in sources],
        }
        if lookup:
            payload["premise_check"] = lookup
        return self._generate(payload, instructions, schema)

    def _generate(self, payload, instructions, schema, *, max_output_tokens=2400):
        if not self.key and not self.gateway_key:
            raise GenerationUnavailable("Set GEMINI_API_KEY in .env and restart the server.")

        if self.gateway_key:
            return self._generate_gateway(payload, instructions, schema, max_output_tokens)

        try:
            from google import genai
            from google.genai import types

            with genai.Client(api_key=self.key, http_options=types.HttpOptions(timeout=self.timeout * 1000)) as client:
                add_metric("model_calls", 1)
                result = client.models.generate_content(
                    model=self.model,
                    contents=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    config=types.GenerateContentConfig(
                        system_instruction=instructions,
                        temperature=0.0,
                        top_p=0.1,
                        response_mime_type="application/json",
                        response_json_schema=schema.model_json_schema(),
                        max_output_tokens=max_output_tokens,
                    ),
                )
        except Exception as error:
            message = {
                401: "Gemini rejected the API key. Check GEMINI_API_KEY in .env.",
                403: "Gemini denied access for this project. Check project permissions in Google AI Studio.",
                404: f"Gemini model {self.model} is unavailable for this project. Update GEMINI_MODEL in .env.",
                429: "Gemini quota or rate limit reached. Check your Google AI Studio usage and retry.",
                503: "Gemini is temporarily unavailable. Try again shortly.",
            }.get(getattr(error, "code", None), "Gemini request failed. Check the API key and connection.")
            raise GenerationUnavailable(message) from error
        if usage := result.usage_metadata:
            add_metric("input_tokens", usage.prompt_token_count or 0)
            add_metric("output_tokens", usage.candidates_token_count or 0)
            add_metric("thinking_tokens", usage.thoughts_token_count or 0)
            if self.model == "gemini-3.5-flash-lite":
                # Standard paid text rates, verified against the Gemini API pricing page.
                input_count = usage.prompt_token_count or 0
                output_count = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
                add_metric("estimated_paid_usd", round((input_count * 0.30 + output_count * 2.50) / 1_000_000, 8))
        return (result.text or "").strip()

    def _generate_gateway(self, payload, instructions, schema, max_output_tokens):
        """Call Future AGI's OpenAI-compatible gateway, keeping direct Gemini as fallback."""
        request_body = {
            "model": self.gateway_model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
            ],
            "temperature": 0.0,
            "top_p": 0.1,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            self.gateway_base_url + "/chat/completions",
            data=json.dumps(request_body, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.gateway_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            if not content:
                raise ValueError("Future AGI returned an empty response")
            usage = result.get("usage") or {}
            add_metric("model_calls", 1)
            add_metric("input_tokens", usage.get("prompt_tokens", 0))
            add_metric("output_tokens", usage.get("completion_tokens", 0))
            return content.strip()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            if error.code in (401, 403):
                raise GenerationUnavailable("Future AGI gateway rejected the key or model. Check FUTURE_AGI_GATEWAY_KEY and allowed model.") from error
            raise GenerationUnavailable(f"Future AGI gateway request failed ({error.code}): {detail}") from error
        except Exception as error:
            if isinstance(error, GenerationUnavailable):
                raise
            raise GenerationUnavailable("Future AGI gateway request failed. Check the gateway URL and network.") from error
