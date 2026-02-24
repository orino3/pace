"""
PDF complaint analyzer using LLM to extract structured legal intelligence.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Any

try:
    import pdfplumber
except ImportError as exc:  # pragma: no cover - PDF processing is mandatory
    raise ImportError("pdfplumber is required to extract text from PDFs.") from exc

try:
    import yaml
except ImportError as exc:  # pragma: no cover - configuration loading is mandatory
    raise ImportError("PyYAML is required to load prompt templates.") from exc


class PromptExecutionError(RuntimeError):
    """Raised when the LLM prompt fails or returns invalid output."""


# ============================================================================
# PDF Analysis Result Data Models
# ============================================================================


@dataclass
class AnalysisSection:
    """Analysis section classifying the claim type and scope."""
    is_web_accessibility_claim: Optional[bool] = None
    is_physical_access_claim: Optional[bool] = None
    claim_scope: Optional[str] = None
    confidence_score: float = 0.0
    summary_reasoning: Optional[str] = None


@dataclass
class Plaintiff:
    """Plaintiff information."""
    name: Optional[str] = None
    type: Optional[str] = None  # "individual", "organization", or null
    is_class_representative: Optional[bool] = None


@dataclass
class Defendant:
    """Defendant information."""
    name: Optional[str] = None
    role: Optional[str] = None  # "primary", "co-defendant", or null


@dataclass
class CaseMetadata:
    """Legal and procedural context."""
    case_number: Optional[str] = None
    case_title: Optional[str] = None
    court_name: Optional[str] = None
    jurisdiction_state: Optional[str] = None
    jurisdiction_federal_district: Optional[str] = None
    is_federal_case: Optional[bool] = None
    is_class_action: Optional[bool] = None
    filing_date: Optional[str] = None  # YYYY-MM-DD format
    laws_cited: List[str] = field(default_factory=list)
    plaintiffs: List[Plaintiff] = field(default_factory=list)
    defendants: List[Defendant] = field(default_factory=list)
    relief_requested: List[str] = field(default_factory=list)
    jury_trial_demanded: Optional[bool] = None
    doj_guidance_cited: Optional[bool] = None
    plaintiff_access_date: Optional[str] = None  # YYYY-MM-DD format
    product_or_service_sought: Optional[str] = None


@dataclass
class TechStack:
    """Technology stack information."""
    platforms: List[str] = field(default_factory=list)
    is_ecommerce: Optional[bool] = None
    other_tech: List[str] = field(default_factory=list)


@dataclass
class ExistingAccessibilityMeasures:
    """Information about existing accessibility measures."""
    has_accessibility_widget_or_overlay: Optional[bool] = None
    overlay_vendor_suspected: Optional[str] = None
    has_accessibility_statement: Optional[bool] = None
    other_measures: Optional[str] = None


@dataclass
class PriorLitigationMentioned:
    """Information about prior litigation."""
    is_repeat_defendant_mentioned: Optional[bool] = None
    description: Optional[str] = None


@dataclass
class DefendantIntelligence:
    """Lead-qualification and business context."""
    primary_defendant_name: Optional[str] = None
    additional_defendants: List[str] = field(default_factory=list)
    websites: List[str] = field(default_factory=list)
    industry_inferred: Optional[str] = None
    business_description: Optional[str] = None
    headquarters_city: Optional[str] = None
    headquarters_state: Optional[str] = None
    business_size_inferred: Optional[str] = None  # "small_business", "mid_market", "enterprise", "unknown"
    tech_stack: TechStack = field(default_factory=TechStack)
    existing_accessibility_measures: ExistingAccessibilityMeasures = field(default_factory=ExistingAccessibilityMeasures)
    prior_litigation_mentioned: PriorLitigationMentioned = field(default_factory=PriorLitigationMentioned)


@dataclass
class Barrier:
    """Individual accessibility barrier."""
    normalized_label: str = ""
    category: str = ""  # "images", "forms", "navigation", "structure", "media", "documents", "general", "other"
    wcag_sc_suspected: List[str] = field(default_factory=list)
    verbatim_excerpt: Optional[str] = None


@dataclass
class StandardsCited:
    """Standards and regulations cited."""
    wcag_versions: List[str] = field(default_factory=list)
    wcag_levels: List[str] = field(default_factory=list)
    other_standards: List[str] = field(default_factory=list)


@dataclass
class TechnicalAllegations:
    """Detailed technical and experiential data."""
    digital_channels_mentioned: List[str] = field(default_factory=list)
    assistive_tech_used: List[str] = field(default_factory=list)
    user_flows_impacted: List[str] = field(default_factory=list)
    barriers: List[Barrier] = field(default_factory=list)
    standards_cited: StandardsCited = field(default_factory=StandardsCited)
    plaintiff_impact_summary: Optional[str] = None


@dataclass
class SalesInsights:
    """Sales-related strategic insights."""
    urgency_level: Optional[str] = None  # "high", "medium", "low", "unknown"
    lead_fit_notes: Optional[str] = None
    potential_solution_focus: List[str] = field(default_factory=list)


@dataclass
class MarketingInsights:
    """Marketing-related strategic insights."""
    industry_segment: Optional[str] = None
    geo_segment: Optional[str] = None
    key_message_hooks: List[str] = field(default_factory=list)


@dataclass
class LegalInsights:
    """Legal-related strategic insights."""
    risk_flags: List[str] = field(default_factory=list)
    notable_plaintiff_firm: Optional[str] = None


@dataclass
class ProductInsights:
    """Product-related strategic insights."""
    primary_issue_clusters: List[str] = field(default_factory=list)
    testing_focus_areas: List[str] = field(default_factory=list)


@dataclass
class StrategicInsights:
    """Strategic insights for Sales, Marketing, Legal, and Product teams."""
    sales: SalesInsights = field(default_factory=SalesInsights)
    marketing: MarketingInsights = field(default_factory=MarketingInsights)
    legal: LegalInsights = field(default_factory=LegalInsights)
    product: ProductInsights = field(default_factory=ProductInsights)


@dataclass
class PDFAnalysisResult:
    """Complete PDF analysis result structure."""
    analysis: AnalysisSection = field(default_factory=AnalysisSection)
    case_metadata: CaseMetadata = field(default_factory=CaseMetadata)
    defendant_intelligence: DefendantIntelligence = field(default_factory=DefendantIntelligence)
    technical_allegations: TechnicalAllegations = field(default_factory=TechnicalAllegations)
    strategic_insights: StrategicInsights = field(default_factory=StrategicInsights)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> PDFAnalysisResult:
        """Create PDFAnalysisResult from a dictionary (e.g., from JSON)."""
        def parse_analysis(d: Dict[str, Any]) -> AnalysisSection:
            return AnalysisSection(
                is_web_accessibility_claim=d.get("is_web_accessibility_claim"),
                is_physical_access_claim=d.get("is_physical_access_claim"),
                claim_scope=d.get("claim_scope"),
                confidence_score=d.get("confidence_score", 0.0),
                summary_reasoning=d.get("summary_reasoning"),
            )

        def parse_plaintiff(d: Dict[str, Any]) -> Plaintiff:
            return Plaintiff(
                name=d.get("name"),
                type=d.get("type"),
                is_class_representative=d.get("is_class_representative"),
            )

        def parse_defendant(d: Dict[str, Any]) -> Defendant:
            return Defendant(
                name=d.get("name"),
                role=d.get("role"),
            )

        def parse_case_metadata(d: Dict[str, Any]) -> CaseMetadata:
            return CaseMetadata(
                case_number=d.get("case_number"),
                case_title=d.get("case_title"),
                court_name=d.get("court_name"),
                jurisdiction_state=d.get("jurisdiction_state"),
                jurisdiction_federal_district=d.get("jurisdiction_federal_district"),
                is_federal_case=d.get("is_federal_case"),
                is_class_action=d.get("is_class_action"),
                filing_date=d.get("filing_date"),
                laws_cited=d.get("laws_cited", []),
                plaintiffs=[parse_plaintiff(p) for p in d.get("plaintiffs", [])],
                defendants=[parse_defendant(def_) for def_ in d.get("defendants", [])],
                relief_requested=d.get("relief_requested", []),
                jury_trial_demanded=d.get("jury_trial_demanded"),
                doj_guidance_cited=d.get("doj_guidance_cited"),
                plaintiff_access_date=d.get("plaintiff_access_date"),
                product_or_service_sought=d.get("product_or_service_sought"),
            )

        def parse_tech_stack(d: Dict[str, Any]) -> TechStack:
            return TechStack(
                platforms=d.get("platforms", []),
                is_ecommerce=d.get("is_ecommerce"),
                other_tech=d.get("other_tech", []),
            )

        def parse_accessibility_measures(d: Dict[str, Any]) -> ExistingAccessibilityMeasures:
            return ExistingAccessibilityMeasures(
                has_accessibility_widget_or_overlay=d.get("has_accessibility_widget_or_overlay"),
                overlay_vendor_suspected=d.get("overlay_vendor_suspected"),
                has_accessibility_statement=d.get("has_accessibility_statement"),
                other_measures=d.get("other_measures"),
            )

        def parse_prior_litigation(d: Dict[str, Any]) -> PriorLitigationMentioned:
            return PriorLitigationMentioned(
                is_repeat_defendant_mentioned=d.get("is_repeat_defendant_mentioned"),
                description=d.get("description"),
            )

        def parse_defendant_intelligence(d: Dict[str, Any]) -> DefendantIntelligence:
            return DefendantIntelligence(
                primary_defendant_name=d.get("primary_defendant_name"),
                additional_defendants=d.get("additional_defendants", []),
                websites=d.get("websites", []),
                industry_inferred=d.get("industry_inferred"),
                business_description=d.get("business_description"),
                headquarters_city=d.get("headquarters_city"),
                headquarters_state=d.get("headquarters_state"),
                business_size_inferred=d.get("business_size_inferred"),
                tech_stack=parse_tech_stack(d.get("tech_stack", {})),
                existing_accessibility_measures=parse_accessibility_measures(d.get("existing_accessibility_measures", {})),
                prior_litigation_mentioned=parse_prior_litigation(d.get("prior_litigation_mentioned", {})),
            )

        def parse_barrier(d: Dict[str, Any]) -> Barrier:
            return Barrier(
                normalized_label=d.get("normalized_label", ""),
                category=d.get("category", ""),
                wcag_sc_suspected=d.get("wcag_sc_suspected", []),
                verbatim_excerpt=d.get("verbatim_excerpt"),
            )

        def parse_standards_cited(d: Dict[str, Any]) -> StandardsCited:
            return StandardsCited(
                wcag_versions=d.get("wcag_versions", []),
                wcag_levels=d.get("wcag_levels", []),
                other_standards=d.get("other_standards", []),
            )

        def parse_technical_allegations(d: Dict[str, Any]) -> TechnicalAllegations:
            return TechnicalAllegations(
                digital_channels_mentioned=d.get("digital_channels_mentioned", []),
                assistive_tech_used=d.get("assistive_tech_used", []),
                user_flows_impacted=d.get("user_flows_impacted", []),
                barriers=[parse_barrier(b) for b in d.get("barriers", [])],
                standards_cited=parse_standards_cited(d.get("standards_cited", {})),
                plaintiff_impact_summary=d.get("plaintiff_impact_summary"),
            )

        def parse_sales_insights(d: Dict[str, Any]) -> SalesInsights:
            return SalesInsights(
                urgency_level=d.get("urgency_level"),
                lead_fit_notes=d.get("lead_fit_notes"),
                potential_solution_focus=d.get("potential_solution_focus", []),
            )

        def parse_marketing_insights(d: Dict[str, Any]) -> MarketingInsights:
            return MarketingInsights(
                industry_segment=d.get("industry_segment"),
                geo_segment=d.get("geo_segment"),
                key_message_hooks=d.get("key_message_hooks", []),
            )

        def parse_legal_insights(d: Dict[str, Any]) -> LegalInsights:
            return LegalInsights(
                risk_flags=d.get("risk_flags", []),
                notable_plaintiff_firm=d.get("notable_plaintiff_firm"),
            )

        def parse_product_insights(d: Dict[str, Any]) -> ProductInsights:
            return ProductInsights(
                primary_issue_clusters=d.get("primary_issue_clusters", []),
                testing_focus_areas=d.get("testing_focus_areas", []),
            )

        def parse_strategic_insights(d: Dict[str, Any]) -> StrategicInsights:
            return StrategicInsights(
                sales=parse_sales_insights(d.get("sales", {})),
                marketing=parse_marketing_insights(d.get("marketing", {})),
                legal=parse_legal_insights(d.get("legal", {})),
                product=parse_product_insights(d.get("product", {})),
            )

        return cls(
            analysis=parse_analysis(data.get("analysis", {})),
            case_metadata=parse_case_metadata(data.get("case_metadata", {})),
            defendant_intelligence=parse_defendant_intelligence(data.get("defendant_intelligence", {})),
            technical_allegations=parse_technical_allegations(data.get("technical_allegations", {})),
            strategic_insights=parse_strategic_insights(data.get("strategic_insights", {})),
        )


class PDFAnalyzer:
    """
    Extracts text from PDF complaints and analyzes them using LLM prompts.
    """

    def __init__(
        self,
        llm_client,
        *,
        prompts_path: Optional[Path] = None,
        prompt_key: str = "complaint_analyzer",
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.llm_client = llm_client
        self.logger = logger or logging.getLogger(__name__)
        self.prompts_path = Path(prompts_path or Path(__file__).resolve().parents[1] / "config/prompts.yaml")
        self.prompt_key = prompt_key

        self._prompt_registry = self._load_prompts()
        self._prompt_cfg = self._prompt_registry.get(self.prompt_key, {})
        if "template" not in self._prompt_cfg:
            raise ValueError(f"Prompt '{self.prompt_key}' is missing a template in {self.prompts_path}")

    def _load_prompts(self) -> Dict[str, dict]:
        if not self.prompts_path.exists():
            raise FileNotFoundError(f"Prompt configuration file not found at {self.prompts_path}")

        with self.prompts_path.open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle) or {}

        if not isinstance(payload, dict):
            raise ValueError(f"Prompt configuration at {self.prompts_path} must be a mapping.")

        return payload

    def extract_text_from_pdf(self, pdf_path: Path) -> str:
        """
        Extract all text content from a PDF file using pdfplumber.
        """
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        self.logger.debug("Extracting text from PDF: %s", pdf_path)
        text_parts = []

        try:
            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text_parts.append(page_text)
        except Exception as exc:
            raise RuntimeError(f"Failed to extract text from PDF {pdf_path}: {exc}") from exc

        full_text = "\n\n".join(text_parts)
        if not full_text.strip():
            raise ValueError(f"PDF {pdf_path} appears to be empty or unreadable.")

        return full_text

    async def analyze_pdf(self, pdf_path: Path) -> Dict:
        """
        Extract text from PDF and analyze it using the LLM prompt.
        Returns the parsed JSON response.
        """
        complaint_text = self.extract_text_from_pdf(pdf_path)
        return await self.analyze_text(complaint_text)

    async def analyze_text(self, complaint_text: str) -> Dict:
        """
        Analyze complaint text using the LLM prompt.
        Returns the parsed JSON response.
        """
        prompt_template = self._prompt_cfg["template"]
        prompt_text = prompt_template.format(COMPLAINT_TEXT=complaint_text.strip())

        request_kwargs = {
            "model": self._prompt_cfg.get("model", "gpt-5-mini"),
            "input": prompt_text,
        }

        tools = self._prompt_cfg.get("tools") or []
        if tools:
            request_kwargs["tools"] = [{"type": tool_name} for tool_name in tools]

        self.logger.debug("Running complaint analyzer prompt")

        try:
            response = await self.llm_client.responses.create(**request_kwargs)
        except Exception as exc:  # pragma: no cover - depends on client implementation
            raise PromptExecutionError(f"LLM client error: {exc}") from exc

        raw_text = self._extract_response_text(response)
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise PromptExecutionError(f"LLM returned non-JSON output: {exc}") from exc

        return parsed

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
            fragments = []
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


