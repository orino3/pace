"""
LLM-driven website enrichment workflows.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import yaml
except ImportError as exc:  # pragma: no cover - configuration loading is mandatory
    raise ImportError("PyYAML is required to load prompt templates.") from exc

from . import pacer_scraper


@dataclass
class IndustryClassification:
    primary: str
    sub_industry: Optional[str]
    business_model: Optional[str]
    confidence: float


@dataclass
class EnrichmentRecord:
    """Structured enrichment payload for a defendant."""

    case_number: str
    defendant_name: str
    domain: Optional[str]
    industry: Optional[IndustryClassification]
    operating_state: Optional[str]
    state_confidence: Optional[float]
    company_size: Optional[str]
    contact_email: Optional[str]
    tech_stack: Optional[str]
    enrichment_status: str = "Pending"
    enrichment_failure_reason: Optional[str] = None
    match_confidence_score: Optional[float] = None
    metadata: Dict[str, str] = field(default_factory=dict)


@dataclass
class EnrichmentBatch:
    records: List[EnrichmentRecord] = field(default_factory=list)

    def save(self, destination) -> None:
        """Write enrichment results to disk."""
        raise NotImplementedError


class PromptExecutionError(RuntimeError):
    """Raised when the LLM prompt fails or returns invalid output."""


class LLMEnricher:
    """
    Coordinates website discovery, LLM prompts, and enrichment aggregation.
    """

    def __init__(
        self,
        llm_client,
        *,
        prompts_path: Optional[Path] = None,
        website_prompt_key: str = "website_finder",
        max_concurrency: int = 5,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.llm_client = llm_client
        self.logger = logger or logging.getLogger(__name__)
        self.prompts_path = Path(prompts_path or Path(__file__).resolve().parents[1] / "config/prompts.yaml")
        self.website_prompt_key = website_prompt_key
        self.max_concurrency = max(1, int(max_concurrency))

        self._prompt_registry = self._load_prompts()
        self._website_prompt_cfg = self._prompt_registry.get(self.website_prompt_key, {})
        if "template" not in self._website_prompt_cfg:
            raise ValueError(f"Prompt '{self.website_prompt_key}' is missing a template in {self.prompts_path}")

    # ------------------------------------------------------------------ #
    # Public interface
    # ------------------------------------------------------------------ #
    async def enrich(
        self,
        cases: pacer_scraper.CaseBatch,
    ) -> EnrichmentBatch:
        """
        Master entry point for enrichment. Executes website lookups concurrently
        using the OpenAI Async client.

        Steps executed for each case:
        - Run the website finder prompt to identify the official domain.
        - Parse structured enrichment data produced by the LLM.
        - Populate fallback logic when data is missing.
        """

        enrichment_batch = EnrichmentBatch()
        semaphore = asyncio.Semaphore(self.max_concurrency)

        tasks = [
            self._process_case(case, semaphore)
            for case in cases.records
        ]
        records = await asyncio.gather(*tasks)
        enrichment_batch.records.extend(records)

        return enrichment_batch

    async def _process_case(self, case: pacer_scraper.CaseRecord, semaphore: asyncio.Semaphore) -> EnrichmentRecord:
        async with semaphore:
            base_record: EnrichmentRecord = self._initialize_record(case)

            try:
                prompt_payload, raw_text = await self._run_website_prompt(case.defendant_name)
            except PromptExecutionError as exc:
                base_record.enrichment_status = "Failed"
                base_record.enrichment_failure_reason = f"Website discovery prompt failed: {exc}"
                return base_record
            except Exception as exc:  # pragma: no cover - defensive
                base_record.enrichment_status = "Failed"
                base_record.enrichment_failure_reason = f"Unexpected error: {exc}"
                return base_record

            self._apply_prompt_payload(case, base_record, prompt_payload, raw_text)
            self._finalize_status(base_record)
            return base_record

    # ------------------------------------------------------------------ #
    # Prompt orchestration helpers
    # ------------------------------------------------------------------ #
    def _load_prompts(self) -> Dict[str, dict]:
        if not self.prompts_path.exists():
            raise FileNotFoundError(f"Prompt configuration file not found at {self.prompts_path}")

        with self.prompts_path.open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle) or {}

        if not isinstance(payload, dict):
            raise ValueError(f"Prompt configuration at {self.prompts_path} must be a mapping.")

        return payload

    async def _run_website_prompt(self, company_name: str) -> Tuple[Dict, str]:
        prompt_template = self._website_prompt_cfg["template"]
        prompt_text = prompt_template.format(COMPANY_NAME=company_name.strip())

        request_kwargs = {
            "model": self._website_prompt_cfg.get("model", "gpt-5-mini"),
            "input": prompt_text,
        }

        tools = self._website_prompt_cfg.get("tools") or []
        if tools:
            request_kwargs["tools"] = [{"type": tool_name} for tool_name in tools]

        self.logger.debug("Running website prompt for %s", company_name)

        try:
            response = await self.llm_client.responses.create(**request_kwargs)
        except Exception as exc:  # pragma: no cover - depends on client implementation
            raise PromptExecutionError(f"LLM client error: {exc}") from exc

        raw_text = self._extract_response_text(response)
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise PromptExecutionError(f"LLM returned non-JSON output: {exc}") from exc

        return parsed, raw_text

    @staticmethod
    def _extract_response_text(response) -> str:
        """
        Normalize different OpenAI client response shapes to raw text.
        """

        text_variant = getattr(response, "output_text", None)
        if isinstance(text_variant, str) and text_variant.strip():
            return text_variant.strip()

        output_items = getattr(response, "output", None)
        if output_items:
            fragments: List[str] = []
            for item in output_items:
                item_type = getattr(item, "type", None) or item.get("type")
                if item_type != "output_text":
                    continue
                content = getattr(item, "content", None) or item.get("content") or []
                for chunk in content:
                    text = getattr(chunk, "text", None) or chunk.get("text")
                    if text:
                        fragments.append(text)
            if fragments:
                return "".join(fragments).strip()

        choices = getattr(response, "choices", None)
        if choices:
            fragments = []
            for choice in choices:
                if hasattr(choice, "text") and choice.text:
                    fragments.append(choice.text)
                elif hasattr(choice, "message"):
                    content = getattr(choice.message, "content", None)
                    if content:
                        fragments.append(content)
            if fragments:
                return "\n".join(fragments).strip()

        raise PromptExecutionError("LLM response did not contain any text output.")

    # ------------------------------------------------------------------ #
    # Record construction helpers
    # ------------------------------------------------------------------ #
    def _initialize_record(
        self,
        case: pacer_scraper.CaseRecord,
    ) -> EnrichmentRecord:
        record = EnrichmentRecord(
            case_number=case.case_number,
            defendant_name=case.defendant_name,
            domain=None,
            industry=None,
            operating_state=None,
            state_confidence=None,
            company_size=None,
            contact_email=None,
            tech_stack=None,
        )

        return record

    def _apply_prompt_payload(
        self,
        case: pacer_scraper.CaseRecord,
        record: EnrichmentRecord,
        payload: Dict,
        raw_text: str,
    ) -> None:
        record.metadata["website_finder_raw"] = raw_text

        identified_url = payload.get("identified_url")
        if identified_url:
            record.domain = identified_url

        record.match_confidence_score = self._safe_float(payload.get("confidence_score"))

        verification_flags = payload.get("verification_flags")
        if verification_flags:
            record.metadata["verification_flags"] = json.dumps(verification_flags)

        reasoning = payload.get("reasoning")
        if reasoning:
            record.metadata["website_reasoning"] = reasoning

        enrichment_block = payload.get("enrichment_data")
        if not isinstance(enrichment_block, dict):
            enrichment_block = {}

        record.industry = self._classify_industry(enrichment_block.get("industry"))

        operating_state_payload = enrichment_block.get("operating_state")
        operating_state, state_confidence = self._determine_operating_state(case, operating_state_payload)
        record.operating_state = operating_state
        record.state_confidence = state_confidence
        if operating_state_payload and operating_state_payload.get("note"):
            record.metadata["operating_state_note"] = operating_state_payload["note"]

        company_size_payload = enrichment_block.get("company_size")
        if company_size_payload:
            record.company_size = company_size_payload.get("value")
            if company_size_payload.get("note"):
                record.metadata["company_size_note"] = company_size_payload["note"]

        contact_payload = enrichment_block.get("contact_email")
        if contact_payload:
            record.contact_email = contact_payload.get("value")
            if contact_payload.get("note"):
                record.metadata["contact_email_note"] = contact_payload["note"]

        tech_stack_payload = enrichment_block.get("tech_stack")
        if tech_stack_payload:
            record.tech_stack = tech_stack_payload.get("value")
            if tech_stack_payload.get("note"):
                record.metadata["tech_stack_note"] = tech_stack_payload["note"]

    def _finalize_status(self, record: EnrichmentRecord) -> None:
        domain_ok = bool(record.domain)
        industry_ok = record.industry is not None
        state_ok = bool(record.operating_state)

        if domain_ok and industry_ok and state_ok:
            record.enrichment_status = "Complete"
            record.enrichment_failure_reason = None
            return

        if domain_ok or industry_ok or state_ok:
            record.enrichment_status = "Partial"
            if not record.enrichment_failure_reason:
                missing = []
                if not domain_ok:
                    missing.append("domain")
                if not industry_ok:
                    missing.append("industry")
                if not state_ok:
                    missing.append("operating_state")
                record.enrichment_failure_reason = f"Missing fields: {', '.join(missing)}"
            return

        record.enrichment_status = "Failed"
        if not record.enrichment_failure_reason:
            record.enrichment_failure_reason = "LLM did not return usable website data."

    # ------------------------------------------------------------------ #
    # Data extraction helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _safe_float(value: Optional[object]) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _classify_industry(self, industry_payload: Optional[Dict]) -> Optional[IndustryClassification]:
        """Parse the LLM-provided industry block into a dataclass."""

        if not industry_payload:
            return None

        primary = industry_payload.get("primary")
        if not primary:
            return None

        return IndustryClassification(
            primary=primary,
            sub_industry=industry_payload.get("sub_industry"),
            business_model=industry_payload.get("business_model"),
            confidence=float(industry_payload.get("confidence") or 0.0),
        )

    def _determine_operating_state(
        self,
        case: pacer_scraper.CaseRecord,
        state_payload: Optional[Dict],
    ) -> Tuple[Optional[str], Optional[float]]:
        """Combine case metadata and LLM state output to finalize operating state."""

        if state_payload:
            state_value = state_payload.get("value")
            if state_value:
                return state_value, self._safe_float(state_payload.get("confidence"))

        if case.initial_business_states:
            return case.initial_business_states[0], 40.0

        inferred = self._infer_state_from_district(case.court_district)
        if inferred:
            return inferred, 25.0

        return None, None

    @staticmethod
    def _infer_state_from_district(court_district: Optional[str]) -> Optional[str]:
        if not court_district:
            return None

        normalized = court_district.upper()
        for code, states in getattr(pacer_scraper, "COURT_STATE_MAP", {}).items():
            if code in normalized and states:
                return states[0]

        # Fall back to grabbing a standalone 2-letter token.
        tokens = normalized.replace(",", " ").split()
        for token in tokens:
            if len(token) == 2 and token.isalpha():
                return token

        return None
