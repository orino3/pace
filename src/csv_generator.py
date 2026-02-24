"""
Generating the daily accessibility lawsuits CSV.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

from . import pacer_scraper, llm_enricher


@dataclass
class CSVSchemaField:
    """Represents a required CSV column and its metadata."""

    name: str
    description: str
    required: bool = True


@dataclass
class CSVRow:
    """Data model for a single CSV row representing a lawsuit case."""
    
    # Core case information
    case_number: str
    filing_date: str  # YYYY-MM-DD format
    defendant_name: str
    court_district: str
    case_status: str
    nature_of_suit: str = ""
    plaintiff_name: str = ""
    plaintiff_attorney: str = ""
    case_description: str = ""
    pacer_url: str = ""
    
    # Enrichment data
    defendant_website: str = ""
    business_industry: str = ""
    business_sub_industry: str = ""
    business_state: str = ""
    business_model: str = ""
    company_size: str = ""
    tech_stack: str = ""
    contact_email: str = ""
    enrichment_status: str = ""
    enrichment_failure_reason: str = ""
    match_confidence_score: str = ""
    
    # Document download data
    document_download_status: str = ""
    document_download_error: str = ""
    document_page_count: str = ""
    document_file_path: str = ""
    
    # PDF analysis data
    doc_analysis_is_web_claim: str = ""
    doc_analysis_is_physical_claim: str = ""
    doc_analysis_claim_scope: str = ""
    doc_analysis_confidence: str = ""
    doc_analysis_summary: str = ""
    
    # Case metadata from PDF
    doc_analysis_case_number: str = ""
    doc_analysis_case_title: str = ""
    doc_analysis_court_name: str = ""
    doc_analysis_jurisdiction_state: str = ""
    doc_analysis_jurisdiction_federal_district: str = ""
    doc_analysis_is_federal_case: str = ""
    doc_analysis_is_class_action: str = ""
    doc_analysis_filing_date: str = ""
    doc_analysis_laws_cited: str = ""
    doc_analysis_plaintiffs: str = ""
    doc_analysis_defendants: str = ""
    doc_analysis_relief_requested: str = ""
    doc_analysis_jury_trial_demanded: str = ""
    doc_analysis_doj_guidance_cited: str = ""
    doc_analysis_plaintiff_access_date: str = ""
    doc_analysis_product_or_service_sought: str = ""
    
    # Defendant intelligence
    doc_analysis_primary_defendant: str = ""
    doc_analysis_additional_defendants: str = ""
    doc_analysis_websites: str = ""
    doc_analysis_industry_inferred: str = ""
    doc_analysis_business_description: str = ""
    doc_analysis_headquarters_city: str = ""
    doc_analysis_headquarters_state: str = ""
    doc_analysis_business_size_inferred: str = ""
    doc_analysis_tech_stack_platforms: str = ""
    doc_analysis_tech_stack_is_ecommerce: str = ""
    doc_analysis_tech_stack_other_tech: str = ""
    doc_analysis_has_accessibility_widget: str = ""
    doc_analysis_overlay_vendor_suspected: str = ""
    doc_analysis_has_accessibility_statement: str = ""
    doc_analysis_other_accessibility_measures: str = ""
    doc_analysis_is_repeat_defendant: str = ""
    doc_analysis_prior_litigation_description: str = ""
    
    # Technical allegations
    doc_analysis_digital_channels_mentioned: str = ""
    doc_analysis_assistive_tech_used: str = ""
    doc_analysis_user_flows_impacted: str = ""
    doc_analysis_barriers_count: str = ""
    doc_analysis_barriers_summary: str = ""
    doc_analysis_wcag_versions: str = ""
    doc_analysis_wcag_levels: str = ""
    doc_analysis_other_standards: str = ""
    doc_analysis_plaintiff_impact_summary: str = ""
    
    # Strategic insights
    doc_analysis_urgency_level: str = ""
    doc_analysis_lead_fit_notes: str = ""
    doc_analysis_potential_solution_focus: str = ""
    doc_analysis_industry_segment: str = ""
    doc_analysis_geo_segment: str = ""
    doc_analysis_key_message_hooks: str = ""
    doc_analysis_risk_flags: str = ""
    doc_analysis_notable_plaintiff_firm: str = ""
    doc_analysis_primary_issue_clusters: str = ""
    doc_analysis_testing_focus_areas: str = ""
    
    # Accessibility data (placeholder fields)
    accessibility_score: str = ""
    accessibility_violations: str = ""
    top_violations: str = ""
    
    # Pipeline status fields
    pacer_scraper_status: str = "Success"  # Success/Failed
    document_download_status_pipeline: str = "Skipped"  # Success/Failed/Skipped
    pdf_analysis_status: str = "Skipped"  # Success/Failed/Skipped
    llm_enrichment_status_pipeline: str = "Skipped"  # Success/Failed/Skipped
    csv_generation_status: str = "Success"  # Success/Failed
    
    # Processing metadata
    processing_date: str = ""  # YYYY-MM-DD format
    enrichment_retry: int = 0  # Retry counter for enrichment
    
    # Additional metadata fields
    state_confidence: str = ""
    initial_business_states: str = ""
    raw_payload_path: str = ""
    website_reasoning: str = ""
    operating_state_note: str = ""
    company_size_note: str = ""
    contact_email_note: str = ""
    tech_stack_note: str = ""
    verification_flags: str = ""
    website_finder_raw: str = ""
    
    def to_dict(self) -> Dict[str, str]:
        """Convert CSVRow to dictionary for CSV writing."""
        return {
            "case_number": self.case_number,
            "filing_date": self.filing_date,
            "defendant_name": self.defendant_name,
            "defendant_website": self.defendant_website,
            "business_industry": self.business_industry,
            "business_sub_industry": self.business_sub_industry,
            "business_state": self.business_state,
            "business_model": self.business_model,
            "company_size": self.company_size,
            "court_district": self.court_district,
            "case_status": self.case_status,
            "nature_of_suit": self.nature_of_suit,
            "plaintiff_name": self.plaintiff_name,
            "plaintiff_attorney": self.plaintiff_attorney,
            "case_description": self.case_description,
            "pacer_url": self.pacer_url,
            "accessibility_score": self.accessibility_score,
            "accessibility_violations": self.accessibility_violations,
            "top_violations": self.top_violations,
            "tech_stack": self.tech_stack,
            "contact_email": self.contact_email,
            "enrichment_status": self.enrichment_status,
            "enrichment_failure_reason": self.enrichment_failure_reason,
            "match_confidence_score": self.match_confidence_score,
            "document_download_status": self.document_download_status,
            "document_download_error": self.document_download_error,
            "document_page_count": self.document_page_count,
            "document_file_path": self.document_file_path,
            "doc_analysis_is_web_claim": self.doc_analysis_is_web_claim,
            "doc_analysis_is_physical_claim": self.doc_analysis_is_physical_claim,
            "doc_analysis_claim_scope": self.doc_analysis_claim_scope,
            "doc_analysis_confidence": self.doc_analysis_confidence,
            "doc_analysis_summary": self.doc_analysis_summary,
            "doc_analysis_case_number": self.doc_analysis_case_number,
            "doc_analysis_case_title": self.doc_analysis_case_title,
            "doc_analysis_court_name": self.doc_analysis_court_name,
            "doc_analysis_jurisdiction_state": self.doc_analysis_jurisdiction_state,
            "doc_analysis_jurisdiction_federal_district": self.doc_analysis_jurisdiction_federal_district,
            "doc_analysis_is_federal_case": self.doc_analysis_is_federal_case,
            "doc_analysis_is_class_action": self.doc_analysis_is_class_action,
            "doc_analysis_filing_date": self.doc_analysis_filing_date,
            "doc_analysis_laws_cited": self.doc_analysis_laws_cited,
            "doc_analysis_plaintiffs": self.doc_analysis_plaintiffs,
            "doc_analysis_defendants": self.doc_analysis_defendants,
            "doc_analysis_relief_requested": self.doc_analysis_relief_requested,
            "doc_analysis_jury_trial_demanded": self.doc_analysis_jury_trial_demanded,
            "doc_analysis_doj_guidance_cited": self.doc_analysis_doj_guidance_cited,
            "doc_analysis_plaintiff_access_date": self.doc_analysis_plaintiff_access_date,
            "doc_analysis_product_or_service_sought": self.doc_analysis_product_or_service_sought,
            "doc_analysis_primary_defendant": self.doc_analysis_primary_defendant,
            "doc_analysis_additional_defendants": self.doc_analysis_additional_defendants,
            "doc_analysis_websites": self.doc_analysis_websites,
            "doc_analysis_industry_inferred": self.doc_analysis_industry_inferred,
            "doc_analysis_business_description": self.doc_analysis_business_description,
            "doc_analysis_headquarters_city": self.doc_analysis_headquarters_city,
            "doc_analysis_headquarters_state": self.doc_analysis_headquarters_state,
            "doc_analysis_business_size_inferred": self.doc_analysis_business_size_inferred,
            "doc_analysis_tech_stack_platforms": self.doc_analysis_tech_stack_platforms,
            "doc_analysis_tech_stack_is_ecommerce": self.doc_analysis_tech_stack_is_ecommerce,
            "doc_analysis_tech_stack_other_tech": self.doc_analysis_tech_stack_other_tech,
            "doc_analysis_has_accessibility_widget": self.doc_analysis_has_accessibility_widget,
            "doc_analysis_overlay_vendor_suspected": self.doc_analysis_overlay_vendor_suspected,
            "doc_analysis_has_accessibility_statement": self.doc_analysis_has_accessibility_statement,
            "doc_analysis_other_accessibility_measures": self.doc_analysis_other_accessibility_measures,
            "doc_analysis_is_repeat_defendant": self.doc_analysis_is_repeat_defendant,
            "doc_analysis_prior_litigation_description": self.doc_analysis_prior_litigation_description,
            "doc_analysis_digital_channels_mentioned": self.doc_analysis_digital_channels_mentioned,
            "doc_analysis_assistive_tech_used": self.doc_analysis_assistive_tech_used,
            "doc_analysis_user_flows_impacted": self.doc_analysis_user_flows_impacted,
            "doc_analysis_barriers_count": self.doc_analysis_barriers_count,
            "doc_analysis_barriers_summary": self.doc_analysis_barriers_summary,
            "doc_analysis_wcag_versions": self.doc_analysis_wcag_versions,
            "doc_analysis_wcag_levels": self.doc_analysis_wcag_levels,
            "doc_analysis_other_standards": self.doc_analysis_other_standards,
            "doc_analysis_plaintiff_impact_summary": self.doc_analysis_plaintiff_impact_summary,
            "doc_analysis_urgency_level": self.doc_analysis_urgency_level,
            "doc_analysis_lead_fit_notes": self.doc_analysis_lead_fit_notes,
            "doc_analysis_potential_solution_focus": self.doc_analysis_potential_solution_focus,
            "doc_analysis_industry_segment": self.doc_analysis_industry_segment,
            "doc_analysis_geo_segment": self.doc_analysis_geo_segment,
            "doc_analysis_key_message_hooks": self.doc_analysis_key_message_hooks,
            "doc_analysis_risk_flags": self.doc_analysis_risk_flags,
            "doc_analysis_notable_plaintiff_firm": self.doc_analysis_notable_plaintiff_firm,
            "doc_analysis_primary_issue_clusters": self.doc_analysis_primary_issue_clusters,
            "doc_analysis_testing_focus_areas": self.doc_analysis_testing_focus_areas,
            "processing_date": self.processing_date,
            "pacer_scraper_status": self.pacer_scraper_status,
            "document_download_status_pipeline": self.document_download_status_pipeline,
            "pdf_analysis_status": self.pdf_analysis_status,
            "llm_enrichment_status_pipeline": self.llm_enrichment_status_pipeline,
            "csv_generation_status": self.csv_generation_status,
            "enrichment_retry": str(self.enrichment_retry),
            "state_confidence": self.state_confidence,
            "initial_business_states": self.initial_business_states,
            "raw_payload_path": self.raw_payload_path,
            "website_reasoning": self.website_reasoning,
            "operating_state_note": self.operating_state_note,
            "company_size_note": self.company_size_note,
            "contact_email_note": self.contact_email_note,
            "tech_stack_note": self.tech_stack_note,
            "verification_flags": self.verification_flags,
            "website_finder_raw": self.website_finder_raw,
        }


class CSVGenerator:
    """Assembles enriched data into the final CSV file."""

    SCHEMA: List[CSVSchemaField] = [
        CSVSchemaField("case_number", "PACER case identifier"),
        CSVSchemaField("filing_date", "YYYY-MM-DD"),
        CSVSchemaField("defendant_name", "Company being sued"),
        CSVSchemaField("defendant_website", "Selected domain", required=False),
        CSVSchemaField("business_industry", "Primary industry"),
        CSVSchemaField("business_sub_industry", "Specific niche", required=False),
        CSVSchemaField("business_state", "2-letter code"),
        CSVSchemaField("business_model", "B2B/B2C/etc.", required=False),
        CSVSchemaField("company_size", "Employee estimate", required=False),
        CSVSchemaField("court_district", "Federal district"),
        CSVSchemaField("case_status", "Status"),
        CSVSchemaField("nature_of_suit", "PACER NOS code"),
        CSVSchemaField("plaintiff_name", "Plaintiff", required=False),
        CSVSchemaField("plaintiff_attorney", "Law firm", required=False),
        CSVSchemaField("case_description", "Brief description", required=False),
        CSVSchemaField("pacer_url", "Direct link", required=False),
        CSVSchemaField("accessibility_score", "WCAG level/percentage", required=False),
        CSVSchemaField("accessibility_violations", "Count", required=False),
        CSVSchemaField("top_violations", "Top 3 categories", required=False),
        CSVSchemaField("tech_stack", "CMS/platform", required=False),
        CSVSchemaField("contact_email", "General email", required=False),
        CSVSchemaField("enrichment_status", "Success/Partial/Failed"),
        CSVSchemaField("enrichment_failure_reason", "Why failed", required=False),
        CSVSchemaField("match_confidence_score", "0-100 confidence", required=False),
        CSVSchemaField("document_download_status", "Success/Failed/Skipped", required=False),
        CSVSchemaField("document_download_error", "Download error message", required=False),
        CSVSchemaField("document_page_count", "PDF page count", required=False),
        CSVSchemaField("document_file_path", "Downloaded PDF path", required=False),
        # Analysis section
        CSVSchemaField("doc_analysis_is_web_claim", "Is web accessibility claim", required=False),
        CSVSchemaField("doc_analysis_is_physical_claim", "Is physical access claim", required=False),
        CSVSchemaField("doc_analysis_claim_scope", "Claim scope classification", required=False),
        CSVSchemaField("doc_analysis_confidence", "Analysis confidence score", required=False),
        CSVSchemaField("doc_analysis_summary", "Analysis summary reasoning", required=False),
        # Case metadata
        CSVSchemaField("doc_analysis_case_number", "Case number from PDF", required=False),
        CSVSchemaField("doc_analysis_case_title", "Case title from PDF", required=False),
        CSVSchemaField("doc_analysis_court_name", "Court name from PDF", required=False),
        CSVSchemaField("doc_analysis_jurisdiction_state", "Jurisdiction state from PDF", required=False),
        CSVSchemaField("doc_analysis_jurisdiction_federal_district", "Federal district from PDF", required=False),
        CSVSchemaField("doc_analysis_is_federal_case", "Is federal case from PDF", required=False),
        CSVSchemaField("doc_analysis_is_class_action", "Is class action from PDF", required=False),
        CSVSchemaField("doc_analysis_filing_date", "Filing date from PDF", required=False),
        CSVSchemaField("doc_analysis_laws_cited", "Laws cited in PDF", required=False),
        CSVSchemaField("doc_analysis_plaintiffs", "Plaintiffs from PDF", required=False),
        CSVSchemaField("doc_analysis_defendants", "Defendants from PDF", required=False),
        CSVSchemaField("doc_analysis_relief_requested", "Relief types requested in PDF", required=False),
        CSVSchemaField("doc_analysis_jury_trial_demanded", "Jury trial demanded in PDF", required=False),
        CSVSchemaField("doc_analysis_doj_guidance_cited", "DOJ guidance cited in PDF", required=False),
        CSVSchemaField("doc_analysis_plaintiff_access_date", "Date plaintiff accessed website", required=False),
        CSVSchemaField("doc_analysis_product_or_service_sought", "Product/service plaintiff sought", required=False),
        # Defendant intelligence
        CSVSchemaField("doc_analysis_primary_defendant", "Primary defendant from PDF", required=False),
        CSVSchemaField("doc_analysis_additional_defendants", "Additional defendants from PDF", required=False),
        CSVSchemaField("doc_analysis_websites", "Websites from PDF", required=False),
        CSVSchemaField("doc_analysis_industry_inferred", "Industry inferred from PDF", required=False),
        CSVSchemaField("doc_analysis_business_description", "Business description from PDF", required=False),
        CSVSchemaField("doc_analysis_headquarters_city", "Headquarters city from PDF", required=False),
        CSVSchemaField("doc_analysis_headquarters_state", "Headquarters state from PDF", required=False),
        CSVSchemaField("doc_analysis_business_size_inferred", "Business size inferred from PDF", required=False),
        CSVSchemaField("doc_analysis_tech_stack_platforms", "Tech stack platforms from PDF", required=False),
        CSVSchemaField("doc_analysis_tech_stack_is_ecommerce", "Is ecommerce from PDF", required=False),
        CSVSchemaField("doc_analysis_tech_stack_other_tech", "Other tech from PDF", required=False),
        CSVSchemaField("doc_analysis_has_accessibility_widget", "Has accessibility widget from PDF", required=False),
        CSVSchemaField("doc_analysis_overlay_vendor_suspected", "Overlay vendor suspected from PDF", required=False),
        CSVSchemaField("doc_analysis_has_accessibility_statement", "Has accessibility statement from PDF", required=False),
        CSVSchemaField("doc_analysis_other_accessibility_measures", "Other accessibility measures from PDF", required=False),
        CSVSchemaField("doc_analysis_is_repeat_defendant", "Is repeat defendant from PDF", required=False),
        CSVSchemaField("doc_analysis_prior_litigation_description", "Prior litigation description from PDF", required=False),
        # Technical allegations
        CSVSchemaField("doc_analysis_digital_channels_mentioned", "Digital channels mentioned in PDF", required=False),
        CSVSchemaField("doc_analysis_assistive_tech_used", "Assistive tech used from PDF", required=False),
        CSVSchemaField("doc_analysis_user_flows_impacted", "User flows impacted from PDF", required=False),
        CSVSchemaField("doc_analysis_barriers_count", "Number of barriers identified", required=False),
        CSVSchemaField("doc_analysis_barriers_summary", "Barriers summary", required=False),
        CSVSchemaField("doc_analysis_wcag_versions", "WCAG versions cited in PDF", required=False),
        CSVSchemaField("doc_analysis_wcag_levels", "WCAG levels cited in PDF", required=False),
        CSVSchemaField("doc_analysis_other_standards", "Other standards cited in PDF", required=False),
        CSVSchemaField("doc_analysis_plaintiff_impact_summary", "Plaintiff impact summary from PDF", required=False),
        # Strategic insights - Sales
        CSVSchemaField("doc_analysis_urgency_level", "Sales urgency level", required=False),
        CSVSchemaField("doc_analysis_lead_fit_notes", "Sales lead fit notes", required=False),
        CSVSchemaField("doc_analysis_potential_solution_focus", "Potential solution focus from PDF", required=False),
        # Strategic insights - Marketing
        CSVSchemaField("doc_analysis_industry_segment", "Industry segment from PDF", required=False),
        CSVSchemaField("doc_analysis_geo_segment", "Geo segment from PDF", required=False),
        CSVSchemaField("doc_analysis_key_message_hooks", "Key message hooks from PDF", required=False),
        # Strategic insights - Legal
        CSVSchemaField("doc_analysis_risk_flags", "Risk flags from PDF", required=False),
        CSVSchemaField("doc_analysis_notable_plaintiff_firm", "Notable plaintiff firm from PDF", required=False),
        # Strategic insights - Product
        CSVSchemaField("doc_analysis_primary_issue_clusters", "Primary issue clusters from PDF", required=False),
        CSVSchemaField("doc_analysis_testing_focus_areas", "Testing focus areas from PDF", required=False),
        CSVSchemaField("processing_date", "Date processed"),
    ]

    def __init__(self, output_dir: Path) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def render(
        self,
        csv_rows: List[CSVRow],
        processing_date: Optional[date] = None,
    ) -> Path:
        """
        Write CSV file from a list of CSVRow objects.

        Args:
            csv_rows: List of CSVRow objects to write
            processing_date: Optional processing date (defaults to today if not provided)

        Returns:
            Path to the generated CSV file
        """
        if not csv_rows:
            # Use today's date if no rows and no date provided
            processing_date = processing_date or date.today()
            output_path = self._build_output_path(processing_date)
            # Create empty CSV with headers
            with output_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=[field.name for field in self.SCHEMA])
                writer.writeheader()
            return output_path

        # Convert CSVRow objects to dictionaries
        base_rows = [row.to_dict() for row in csv_rows]

        # Collect all headers
        schema_headers = [field.name for field in self.SCHEMA]
        extra_headers = self._collect_extra_headers(base_rows, schema_headers)
        headers = schema_headers + extra_headers

        # Use processing date from first row or provided date
        if processing_date is None:
            processing_date = date.fromisoformat(csv_rows[0].processing_date) if csv_rows[0].processing_date else date.today()

        output_path = self._build_output_path(processing_date)
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerows(base_rows)

        return output_path
    
    def render_from_data(
        self,
        cases: pacer_scraper.CaseBatch,
        enrichment: llm_enricher.EnrichmentBatch,
        download_results: Optional[Dict[str, Any]] = None,
        doc_analysis_results: Optional[Dict[str, Dict[str, Any]]] = None,
        skip_llm_enrichment: bool = False,
    ) -> Path:
        """
        Legacy method: Combine datasets and write the CSV file.
        This method is kept for backward compatibility but should be replaced
        with render() that accepts CSVRow objects.

        Implementation checklist:
        - Merge on case_number/defendant_name.
        - Apply state precedence rules (enriched vs court-derived).
        - Normalize booleans/dates/arrays to string form.
        - Enforce schema order and provide default empty strings where necessary.
        """

        enrichment = enrichment or llm_enricher.EnrichmentBatch()
        download_results = download_results or {}
        doc_analysis_results = doc_analysis_results or {}

        enrichment_map: Dict[str, llm_enricher.EnrichmentRecord] = {
            record.case_number: record for record in enrichment.records
        }

        processing_date = self._derive_processing_date(cases)
        base_rows: List[dict] = []

        for case in cases.records:
            enrichment_record = enrichment_map.get(case.case_number)
            download_result = download_results.get(case.case_number)
            doc_analysis = doc_analysis_results.get(case.case_number)

            row = self._assemble_row(
                case, 
                enrichment_record, 
                processing_date,
                download_result=download_result,
                doc_analysis=doc_analysis,
                skip_llm_enrichment=skip_llm_enrichment,
            )
            self._validate_schema(row)
            base_rows.append(row)

        # Include enrichment records that reference case numbers not found in PACER results
        for case_number, enrichment_record in enrichment_map.items():
            if any(row["case_number"] == case_number for row in base_rows):
                continue
            row = self._assemble_row(
                None, 
                enrichment_record, 
                processing_date,
                download_result=None,
                doc_analysis=None,
                skip_llm_enrichment=skip_llm_enrichment,
            )
            self._validate_schema(row)
            base_rows.append(row)

        schema_headers = [field.name for field in self.SCHEMA]
        extra_headers = self._collect_extra_headers(base_rows, schema_headers)
        headers = schema_headers + extra_headers

        output_path = self._build_output_path(processing_date)
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerows(base_rows)

        return output_path

    @staticmethod
    def create_csv_row(
        case: Optional[pacer_scraper.CaseRecord],
        enrichment: Optional[llm_enricher.EnrichmentRecord],
        processing_date: date,
        download_result: Optional[Any] = None,
        doc_analysis: Optional[Dict[str, Any]] = None,
        skip_llm_enrichment: bool = False,
        pacer_scraper_status: str = "Success",
        document_download_status_pipeline: str = "Skipped",
        pdf_analysis_status: str = "Skipped",
        llm_enrichment_status_pipeline: str = "Skipped",
        csv_generation_status: str = "Success",
    ) -> CSVRow:
        """
        Create a CSVRow object from case data and enrichment results.
        
        This is a static method that can be called from outside the class
        to prepare CSVRow objects before calling render().
        """
        generator = CSVGenerator(Path("."))  # Temporary instance for helper methods
        row_dict = generator._assemble_row(
            case,
            enrichment,
            processing_date,
            download_result=download_result,
            doc_analysis=doc_analysis,
            skip_llm_enrichment=skip_llm_enrichment,
        )
        
        # Create CSVRow from dict
        return CSVRow(
            case_number=row_dict.get("case_number", ""),
            filing_date=row_dict.get("filing_date", ""),
            defendant_name=row_dict.get("defendant_name", ""),
            court_district=row_dict.get("court_district", ""),
            case_status=row_dict.get("case_status", ""),
            nature_of_suit=row_dict.get("nature_of_suit", ""),
            plaintiff_name=row_dict.get("plaintiff_name", ""),
            plaintiff_attorney=row_dict.get("plaintiff_attorney", ""),
            case_description=row_dict.get("case_description", ""),
            pacer_url=row_dict.get("pacer_url", ""),
            defendant_website=row_dict.get("defendant_website", ""),
            business_industry=row_dict.get("business_industry", ""),
            business_sub_industry=row_dict.get("business_sub_industry", ""),
            business_state=row_dict.get("business_state", ""),
            business_model=row_dict.get("business_model", ""),
            company_size=row_dict.get("company_size", ""),
            tech_stack=row_dict.get("tech_stack", ""),
            contact_email=row_dict.get("contact_email", ""),
            enrichment_status=row_dict.get("enrichment_status", ""),
            enrichment_failure_reason=row_dict.get("enrichment_failure_reason", ""),
            match_confidence_score=row_dict.get("match_confidence_score", ""),
            document_download_status=row_dict.get("document_download_status", ""),
            document_download_error=row_dict.get("document_download_error", ""),
            document_page_count=row_dict.get("document_page_count", ""),
            document_file_path=row_dict.get("document_file_path", ""),
            doc_analysis_is_web_claim=row_dict.get("doc_analysis_is_web_claim", ""),
            doc_analysis_is_physical_claim=row_dict.get("doc_analysis_is_physical_claim", ""),
            doc_analysis_claim_scope=row_dict.get("doc_analysis_claim_scope", ""),
            doc_analysis_confidence=row_dict.get("doc_analysis_confidence", ""),
            doc_analysis_summary=row_dict.get("doc_analysis_summary", ""),
            doc_analysis_case_number=row_dict.get("doc_analysis_case_number", ""),
            doc_analysis_case_title=row_dict.get("doc_analysis_case_title", ""),
            doc_analysis_court_name=row_dict.get("doc_analysis_court_name", ""),
            doc_analysis_jurisdiction_state=row_dict.get("doc_analysis_jurisdiction_state", ""),
            doc_analysis_jurisdiction_federal_district=row_dict.get("doc_analysis_jurisdiction_federal_district", ""),
            doc_analysis_is_federal_case=row_dict.get("doc_analysis_is_federal_case", ""),
            doc_analysis_is_class_action=row_dict.get("doc_analysis_is_class_action", ""),
            doc_analysis_filing_date=row_dict.get("doc_analysis_filing_date", ""),
            doc_analysis_laws_cited=row_dict.get("doc_analysis_laws_cited", ""),
            doc_analysis_plaintiffs=row_dict.get("doc_analysis_plaintiffs", ""),
            doc_analysis_defendants=row_dict.get("doc_analysis_defendants", ""),
            doc_analysis_relief_requested=row_dict.get("doc_analysis_relief_requested", ""),
            doc_analysis_jury_trial_demanded=row_dict.get("doc_analysis_jury_trial_demanded", ""),
            doc_analysis_doj_guidance_cited=row_dict.get("doc_analysis_doj_guidance_cited", ""),
            doc_analysis_plaintiff_access_date=row_dict.get("doc_analysis_plaintiff_access_date", ""),
            doc_analysis_product_or_service_sought=row_dict.get("doc_analysis_product_or_service_sought", ""),
            doc_analysis_primary_defendant=row_dict.get("doc_analysis_primary_defendant", ""),
            doc_analysis_additional_defendants=row_dict.get("doc_analysis_additional_defendants", ""),
            doc_analysis_websites=row_dict.get("doc_analysis_websites", ""),
            doc_analysis_industry_inferred=row_dict.get("doc_analysis_industry_inferred", ""),
            doc_analysis_business_description=row_dict.get("doc_analysis_business_description", ""),
            doc_analysis_headquarters_city=row_dict.get("doc_analysis_headquarters_city", ""),
            doc_analysis_headquarters_state=row_dict.get("doc_analysis_headquarters_state", ""),
            doc_analysis_business_size_inferred=row_dict.get("doc_analysis_business_size_inferred", ""),
            doc_analysis_tech_stack_platforms=row_dict.get("doc_analysis_tech_stack_platforms", ""),
            doc_analysis_tech_stack_is_ecommerce=row_dict.get("doc_analysis_tech_stack_is_ecommerce", ""),
            doc_analysis_tech_stack_other_tech=row_dict.get("doc_analysis_tech_stack_other_tech", ""),
            doc_analysis_has_accessibility_widget=row_dict.get("doc_analysis_has_accessibility_widget", ""),
            doc_analysis_overlay_vendor_suspected=row_dict.get("doc_analysis_overlay_vendor_suspected", ""),
            doc_analysis_has_accessibility_statement=row_dict.get("doc_analysis_has_accessibility_statement", ""),
            doc_analysis_other_accessibility_measures=row_dict.get("doc_analysis_other_accessibility_measures", ""),
            doc_analysis_is_repeat_defendant=row_dict.get("doc_analysis_is_repeat_defendant", ""),
            doc_analysis_prior_litigation_description=row_dict.get("doc_analysis_prior_litigation_description", ""),
            doc_analysis_digital_channels_mentioned=row_dict.get("doc_analysis_digital_channels_mentioned", ""),
            doc_analysis_assistive_tech_used=row_dict.get("doc_analysis_assistive_tech_used", ""),
            doc_analysis_user_flows_impacted=row_dict.get("doc_analysis_user_flows_impacted", ""),
            doc_analysis_barriers_count=row_dict.get("doc_analysis_barriers_count", ""),
            doc_analysis_barriers_summary=row_dict.get("doc_analysis_barriers_summary", ""),
            doc_analysis_wcag_versions=row_dict.get("doc_analysis_wcag_versions", ""),
            doc_analysis_wcag_levels=row_dict.get("doc_analysis_wcag_levels", ""),
            doc_analysis_other_standards=row_dict.get("doc_analysis_other_standards", ""),
            doc_analysis_plaintiff_impact_summary=row_dict.get("doc_analysis_plaintiff_impact_summary", ""),
            doc_analysis_urgency_level=row_dict.get("doc_analysis_urgency_level", ""),
            doc_analysis_lead_fit_notes=row_dict.get("doc_analysis_lead_fit_notes", ""),
            doc_analysis_potential_solution_focus=row_dict.get("doc_analysis_potential_solution_focus", ""),
            doc_analysis_industry_segment=row_dict.get("doc_analysis_industry_segment", ""),
            doc_analysis_geo_segment=row_dict.get("doc_analysis_geo_segment", ""),
            doc_analysis_key_message_hooks=row_dict.get("doc_analysis_key_message_hooks", ""),
            doc_analysis_risk_flags=row_dict.get("doc_analysis_risk_flags", ""),
            doc_analysis_notable_plaintiff_firm=row_dict.get("doc_analysis_notable_plaintiff_firm", ""),
            doc_analysis_primary_issue_clusters=row_dict.get("doc_analysis_primary_issue_clusters", ""),
            doc_analysis_testing_focus_areas=row_dict.get("doc_analysis_testing_focus_areas", ""),
            accessibility_score=row_dict.get("accessibility_score", ""),
            accessibility_violations=row_dict.get("accessibility_violations", ""),
            top_violations=row_dict.get("top_violations", ""),
            pacer_scraper_status=pacer_scraper_status,
            document_download_status_pipeline=document_download_status_pipeline,
            pdf_analysis_status=pdf_analysis_status,
            llm_enrichment_status_pipeline=llm_enrichment_status_pipeline,
            csv_generation_status=csv_generation_status,
            processing_date=processing_date.strftime("%Y-%m-%d"),
            enrichment_retry=0,
            state_confidence=row_dict.get("state_confidence", ""),
            initial_business_states=row_dict.get("initial_business_states", ""),
            raw_payload_path=row_dict.get("raw_payload_path", ""),
            website_reasoning=row_dict.get("website_reasoning", ""),
            operating_state_note=row_dict.get("operating_state_note", ""),
            company_size_note=row_dict.get("company_size_note", ""),
            contact_email_note=row_dict.get("contact_email_note", ""),
            tech_stack_note=row_dict.get("tech_stack_note", ""),
            verification_flags=row_dict.get("verification_flags", ""),
            website_finder_raw=row_dict.get("website_finder_raw", ""),
        )

    def _validate_schema(self, row: dict) -> None:
        """Ensure required columns are present before writing."""

        for field in self.SCHEMA:
            value = row.get(field.name)
            if value is None:
                row[field.name] = ""

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _assemble_row(
        self,
        case: Optional[pacer_scraper.CaseRecord],
        enrichment: Optional[llm_enricher.EnrichmentRecord],
        processing_date: date,
        download_result: Optional[Any] = None,
        doc_analysis: Optional[Dict[str, Any]] = None,
        skip_llm_enrichment: bool = False,
    ) -> Dict[str, str]:
        def first_non_empty(*values: Optional[str]) -> str:
            for value in values:
                if isinstance(value, str) and value.strip():
                    return value.strip()
            return ""

        def format_date(value: Optional[datetime]) -> str:
            if not value:
                return ""
            if value.tzinfo is None:
                return value.strftime("%Y-%m-%d")
            return value.astimezone(timezone.utc).strftime("%Y-%m-%d")

        def stringify(value) -> str:
            if value is None:
                return ""
            if isinstance(value, (list, tuple, set)):
                return " | ".join(stringify(item) for item in value if item is not None)
            if isinstance(value, (float, int)):
                return f"{value}".rstrip("0").rstrip(".") if "." in f"{value}" else f"{value}"
            return str(value)

        case_number = first_non_empty(getattr(case, "case_number", None), getattr(enrichment, "case_number", None))
        filing_date = format_date(getattr(case, "filing_date", None))
        defendant_name = first_non_empty(
            getattr(case, "defendant_name", None),
            getattr(enrichment, "defendant_name", None),
        )

        defendant_website = getattr(enrichment, "domain", None) or ""

        industry = getattr(enrichment, "industry", None)

        business_state = self._resolve_business_state(case, enrichment)

        # Extract download status
        download_status = ""
        download_error = ""
        document_page_count = ""
        document_file_path = ""
        
        if download_result:
            if hasattr(download_result, 'success'):
                download_status = "Success" if download_result.success else ("Skipped" if download_result.skipped_reason else "Failed")
                download_error = getattr(download_result, 'error_message', None) or getattr(download_result, 'skipped_reason', None) or ""
                document_page_count = stringify(getattr(download_result, 'page_count', None))
                document_file_path = getattr(download_result, 'gcs_path', None) or ""
            elif isinstance(download_result, dict):
                download_status = "Success" if download_result.get('success') else ("Skipped" if download_result.get('skipped_reason') else "Failed")
                download_error = download_result.get('error_message') or download_result.get('skipped_reason') or ""
                document_page_count = stringify(download_result.get('page_count'))
                document_file_path = download_result.get('gcs_path') or ""
        
        # Extract PDF analysis results
        pdf_fields = self._extract_doc_analysis_fields(doc_analysis)
        
        # Decide enrichment_status: mark as Skipped when enrichment is intentionally disabled
        if skip_llm_enrichment and enrichment is None:
            enrichment_status = "Skipped"
        else:
            enrichment_status = getattr(enrichment, "enrichment_status", None) or "Missing"
        
        base_row = {
            "case_number": case_number,
            "filing_date": filing_date,
            "defendant_name": defendant_name,
            "defendant_website": defendant_website,
            "business_industry": getattr(industry, "primary", None) or "",
            "business_sub_industry": getattr(industry, "sub_industry", None) or "",
            "business_state": business_state or "",
            "business_model": getattr(industry, "business_model", None) or "",
            "company_size": getattr(enrichment, "company_size", None) or "",
            "court_district": getattr(case, "court_district", None) or "",
            "case_status": getattr(case, "case_status", None) or "",
            "nature_of_suit": getattr(case, "nature_of_suit", None) or "",
            "plaintiff_name": getattr(case, "plaintiff_name", None) or "",
            "plaintiff_attorney": getattr(case, "plaintiff_attorney", None) or "",
            "case_description": getattr(case, "case_description", None) or "",
            "pacer_url": getattr(case, "pacer_url", None) or "",
            "accessibility_score": "",
            "accessibility_violations": "",
            "top_violations": "",
            "tech_stack": getattr(enrichment, "tech_stack", None) or "",
            "contact_email": getattr(enrichment, "contact_email", None) or "",
            "enrichment_status": enrichment_status,
            "enrichment_failure_reason": getattr(enrichment, "enrichment_failure_reason", None) or "",
            "match_confidence_score": self._format_score(getattr(enrichment, "match_confidence_score", None)),
            "document_download_status": download_status,
            "document_download_error": download_error,
            "document_page_count": document_page_count,
            "document_file_path": document_file_path,
            **pdf_fields,
            "processing_date": processing_date.strftime("%Y-%m-%d"),
        }

        # Supplemental fields for downstream analytics
        base_row.update(
            {
                "state_confidence": self._format_score(getattr(enrichment, "state_confidence", None)),
                "initial_business_states": stringify(getattr(case, "initial_business_states", None)),
                "raw_payload_path": stringify(getattr(case, "raw_payload_path", None)),
                "website_reasoning": self._pull_metadata(enrichment, "website_reasoning"),
                "operating_state_note": self._pull_metadata(enrichment, "operating_state_note"),
                "company_size_note": self._pull_metadata(enrichment, "company_size_note"),
                "contact_email_note": self._pull_metadata(enrichment, "contact_email_note"),
                "tech_stack_note": self._pull_metadata(enrichment, "tech_stack_note"),
                "verification_flags": self._pull_metadata(enrichment, "verification_flags"),
                "website_finder_raw": self._pull_metadata(enrichment, "website_finder_raw"),
            }
        )

        return {key: stringify(value) for key, value in base_row.items()}

    def _collect_extra_headers(self, rows: List[dict], base_headers: List[str]) -> List[str]:
        extra_fields: List[str] = []
        seen = set(base_headers)

        for row in rows:
            for key in row.keys():
                if key in seen:
                    continue
                if key not in extra_fields:
                    extra_fields.append(key)
        return extra_fields

    def _build_output_path(self, run_date: date) -> Path:
        filename = f"accessibility_lawsuits_{run_date.strftime('%Y-%m-%d')}.csv"
        return self.output_dir / filename

    @staticmethod
    def _derive_processing_date(batch: pacer_scraper.CaseBatch) -> date:
        generated_at = getattr(batch, "generated_at", None)
        if isinstance(generated_at, datetime):
            return generated_at.date()
        return date.today()

    def _resolve_business_state(
        self,
        case: Optional[pacer_scraper.CaseRecord],
        enrichment: Optional[llm_enricher.EnrichmentRecord],
    ) -> Optional[str]:
        enriched_state = getattr(enrichment, "operating_state", None)
        if enriched_state:
            return enriched_state
        case_states = getattr(case, "initial_business_states", None) or []
        if case_states:
            return case_states[0]
        court_district = getattr(case, "court_district", None)
        if court_district:
            return llm_enricher.LLMEnricher._infer_state_from_district(court_district)  # pragma: no cover - fallback path
        return None

    @staticmethod
    def _format_score(*values: Optional[float]) -> str:
        for value in values:
            if value is None:
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if number.is_integer():
                return str(int(number))
            return f"{number:.2f}".rstrip("0").rstrip(".")
        return ""

    @staticmethod
    def _pull_metadata(enrichment: Optional[llm_enricher.EnrichmentRecord], key: str) -> str:
        if not enrichment or not enrichment.metadata:
            return ""
        return enrichment.metadata.get(key, "")
    
    def _extract_doc_analysis_fields(self, doc_analysis: Optional[Dict[str, Any]]) -> Dict[str, str]:
        """Extract and flatten PDF analysis results into CSV fields."""
        def safe_get(data: Any, *keys: str, default: Any = None) -> Any:
            """Safely navigate nested dict structure."""
            current = data
            for key in keys:
                if isinstance(current, dict):
                    current = current.get(key)
                else:
                    return default
                if current is None:
                    return default
            return current
        
        def stringify(value: Any) -> str:
            """Convert value to string, handling lists and None."""
            if value is None:
                return ""
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, (list, tuple)):
                return " | ".join(str(item) for item in value if item is not None)
            if isinstance(value, dict):
                return str(value)
            return str(value)
        
        def stringify_list_of_objects(value: Any) -> str:
            """Convert list of objects to string representation."""
            if not isinstance(value, (list, tuple)):
                return ""
            items = []
            for item in value:
                if isinstance(item, dict):
                    # Extract key fields from objects
                    if "name" in item:
                        items.append(item["name"])
                    elif "normalized_label" in item:
                        items.append(item["normalized_label"])
                    else:
                        items.append(str(item))
                else:
                    items.append(str(item))
            return " | ".join(items) if items else ""
        
        if not doc_analysis or not isinstance(doc_analysis, dict):
            # Return empty dict with all expected keys
            return self._get_empty_doc_analysis_fields()
        
        # Extract analysis section
        analysis = safe_get(doc_analysis, "analysis", default={})
        is_web_claim = safe_get(analysis, "is_web_accessibility_claim")
        is_physical_claim = safe_get(analysis, "is_physical_access_claim")
        claim_scope = safe_get(analysis, "claim_scope")
        confidence = safe_get(analysis, "confidence_score")
        summary = safe_get(analysis, "summary_reasoning")
        
        # Extract case metadata
        case_metadata = safe_get(doc_analysis, "case_metadata", default={})
        case_number = safe_get(case_metadata, "case_number")
        case_title = safe_get(case_metadata, "case_title")
        court_name = safe_get(case_metadata, "court_name")
        jurisdiction_state = safe_get(case_metadata, "jurisdiction_state")
        jurisdiction_federal_district = safe_get(case_metadata, "jurisdiction_federal_district")
        is_federal_case = safe_get(case_metadata, "is_federal_case")
        is_class_action = safe_get(case_metadata, "is_class_action")
        filing_date = safe_get(case_metadata, "filing_date")
        laws_cited = safe_get(case_metadata, "laws_cited", default=[])
        plaintiffs = safe_get(case_metadata, "plaintiffs", default=[])
        defendants = safe_get(case_metadata, "defendants", default=[])
        relief_requested = safe_get(case_metadata, "relief_requested", default=[])
        jury_trial_demanded = safe_get(case_metadata, "jury_trial_demanded")
        doj_guidance_cited = safe_get(case_metadata, "doj_guidance_cited")
        plaintiff_access_date = safe_get(case_metadata, "plaintiff_access_date")
        product_or_service_sought = safe_get(case_metadata, "product_or_service_sought")
        
        # Extract defendant intelligence
        defendant_intel = safe_get(doc_analysis, "defendant_intelligence", default={})
        primary_defendant = safe_get(defendant_intel, "primary_defendant_name")
        additional_defendants = safe_get(defendant_intel, "additional_defendants", default=[])
        websites = safe_get(defendant_intel, "websites", default=[])
        industry_inferred = safe_get(defendant_intel, "industry_inferred")
        business_description = safe_get(defendant_intel, "business_description")
        headquarters_city = safe_get(defendant_intel, "headquarters_city")
        headquarters_state = safe_get(defendant_intel, "headquarters_state")
        business_size_inferred = safe_get(defendant_intel, "business_size_inferred")
        
        # Extract tech stack
        tech_stack = safe_get(defendant_intel, "tech_stack", default={})
        tech_stack_platforms = safe_get(tech_stack, "platforms", default=[])
        tech_stack_is_ecommerce = safe_get(tech_stack, "is_ecommerce")
        tech_stack_other_tech = safe_get(tech_stack, "other_tech", default=[])
        
        # Extract existing accessibility measures
        accessibility_measures = safe_get(defendant_intel, "existing_accessibility_measures", default={})
        has_accessibility_widget = safe_get(accessibility_measures, "has_accessibility_widget_or_overlay")
        overlay_vendor_suspected = safe_get(accessibility_measures, "overlay_vendor_suspected")
        has_accessibility_statement = safe_get(accessibility_measures, "has_accessibility_statement")
        other_accessibility_measures = safe_get(accessibility_measures, "other_measures")
        
        # Extract prior litigation
        prior_litigation = safe_get(defendant_intel, "prior_litigation_mentioned", default={})
        is_repeat_defendant = safe_get(prior_litigation, "is_repeat_defendant_mentioned")
        prior_litigation_description = safe_get(prior_litigation, "description")
        
        # Extract technical allegations
        tech_allegations = safe_get(doc_analysis, "technical_allegations", default={})
        digital_channels_mentioned = safe_get(tech_allegations, "digital_channels_mentioned", default=[])
        assistive_tech_used = safe_get(tech_allegations, "assistive_tech_used", default=[])
        user_flows_impacted = safe_get(tech_allegations, "user_flows_impacted", default=[])
        barriers = safe_get(tech_allegations, "barriers", default=[])
        barriers_count = len(barriers) if isinstance(barriers, list) else 0
        
        # Create barriers summary (first 3 barriers)
        barriers_summary = ""
        if isinstance(barriers, list) and barriers:
            barrier_excerpts = []
            for barrier in barriers[:3]:
                if isinstance(barrier, dict):
                    excerpt = barrier.get("verbatim_excerpt") or barrier.get("normalized_label") or ""
                    if excerpt:
                        barrier_excerpts.append(excerpt[:100])  # Limit length
            barriers_summary = " | ".join(barrier_excerpts)
        
        # Extract standards cited
        standards = safe_get(tech_allegations, "standards_cited", default={})
        wcag_versions = safe_get(standards, "wcag_versions", default=[])
        wcag_levels = safe_get(standards, "wcag_levels", default=[])
        other_standards = safe_get(standards, "other_standards", default=[])
        plaintiff_impact_summary = safe_get(tech_allegations, "plaintiff_impact_summary")
        
        # Extract strategic insights - Sales
        strategic = safe_get(doc_analysis, "strategic_insights", default={})
        sales = safe_get(strategic, "sales", default={})
        urgency_level = safe_get(sales, "urgency_level")
        lead_fit_notes = safe_get(sales, "lead_fit_notes")
        potential_solution_focus = safe_get(sales, "potential_solution_focus", default=[])
        
        # Extract strategic insights - Marketing
        marketing = safe_get(strategic, "marketing", default={})
        industry_segment = safe_get(marketing, "industry_segment")
        geo_segment = safe_get(marketing, "geo_segment")
        key_message_hooks = safe_get(marketing, "key_message_hooks", default=[])
        
        # Extract strategic insights - Legal
        legal = safe_get(strategic, "legal", default={})
        risk_flags = safe_get(legal, "risk_flags", default=[])
        notable_plaintiff_firm = safe_get(legal, "notable_plaintiff_firm")
        
        # Extract strategic insights - Product
        product = safe_get(strategic, "product", default={})
        primary_issue_clusters = safe_get(product, "primary_issue_clusters", default=[])
        testing_focus_areas = safe_get(product, "testing_focus_areas", default=[])
        
        return {
            # Analysis section
            "doc_analysis_is_web_claim": stringify(is_web_claim),
            "doc_analysis_is_physical_claim": stringify(is_physical_claim),
            "doc_analysis_claim_scope": stringify(claim_scope),
            "doc_analysis_confidence": self._format_score(confidence),
            "doc_analysis_summary": stringify(summary),
            # Case metadata
            "doc_analysis_case_number": stringify(case_number),
            "doc_analysis_case_title": stringify(case_title),
            "doc_analysis_court_name": stringify(court_name),
            "doc_analysis_jurisdiction_state": stringify(jurisdiction_state),
            "doc_analysis_jurisdiction_federal_district": stringify(jurisdiction_federal_district),
            "doc_analysis_is_federal_case": stringify(is_federal_case),
            "doc_analysis_is_class_action": stringify(is_class_action),
            "doc_analysis_filing_date": stringify(filing_date),
            "doc_analysis_laws_cited": stringify(laws_cited),
            "doc_analysis_plaintiffs": stringify_list_of_objects(plaintiffs),
            "doc_analysis_defendants": stringify_list_of_objects(defendants),
            "doc_analysis_relief_requested": stringify(relief_requested),
            "doc_analysis_jury_trial_demanded": stringify(jury_trial_demanded),
            "doc_analysis_doj_guidance_cited": stringify(doj_guidance_cited),
            "doc_analysis_plaintiff_access_date": stringify(plaintiff_access_date),
            "doc_analysis_product_or_service_sought": stringify(product_or_service_sought),
            # Defendant intelligence
            "doc_analysis_primary_defendant": stringify(primary_defendant),
            "doc_analysis_additional_defendants": stringify(additional_defendants),
            "doc_analysis_websites": stringify(websites),
            "doc_analysis_industry_inferred": stringify(industry_inferred),
            "doc_analysis_business_description": stringify(business_description),
            "doc_analysis_headquarters_city": stringify(headquarters_city),
            "doc_analysis_headquarters_state": stringify(headquarters_state),
            "doc_analysis_business_size_inferred": stringify(business_size_inferred),
            "doc_analysis_tech_stack_platforms": stringify(tech_stack_platforms),
            "doc_analysis_tech_stack_is_ecommerce": stringify(tech_stack_is_ecommerce),
            "doc_analysis_tech_stack_other_tech": stringify(tech_stack_other_tech),
            "doc_analysis_has_accessibility_widget": stringify(has_accessibility_widget),
            "doc_analysis_overlay_vendor_suspected": stringify(overlay_vendor_suspected),
            "doc_analysis_has_accessibility_statement": stringify(has_accessibility_statement),
            "doc_analysis_other_accessibility_measures": stringify(other_accessibility_measures),
            "doc_analysis_is_repeat_defendant": stringify(is_repeat_defendant),
            "doc_analysis_prior_litigation_description": stringify(prior_litigation_description),
            # Technical allegations
            "doc_analysis_digital_channels_mentioned": stringify(digital_channels_mentioned),
            "doc_analysis_assistive_tech_used": stringify(assistive_tech_used),
            "doc_analysis_user_flows_impacted": stringify(user_flows_impacted),
            "doc_analysis_barriers_count": str(barriers_count),
            "doc_analysis_barriers_summary": barriers_summary,
            "doc_analysis_wcag_versions": stringify(wcag_versions),
            "doc_analysis_wcag_levels": stringify(wcag_levels),
            "doc_analysis_other_standards": stringify(other_standards),
            "doc_analysis_plaintiff_impact_summary": stringify(plaintiff_impact_summary),
            # Strategic insights - Sales
            "doc_analysis_urgency_level": stringify(urgency_level),
            "doc_analysis_lead_fit_notes": stringify(lead_fit_notes),
            "doc_analysis_potential_solution_focus": stringify(potential_solution_focus),
            # Strategic insights - Marketing
            "doc_analysis_industry_segment": stringify(industry_segment),
            "doc_analysis_geo_segment": stringify(geo_segment),
            "doc_analysis_key_message_hooks": stringify(key_message_hooks),
            # Strategic insights - Legal
            "doc_analysis_risk_flags": stringify(risk_flags),
            "doc_analysis_notable_plaintiff_firm": stringify(notable_plaintiff_firm),
            # Strategic insights - Product
            "doc_analysis_primary_issue_clusters": stringify(primary_issue_clusters),
            "doc_analysis_testing_focus_areas": stringify(testing_focus_areas),
        }
    
    def _get_empty_doc_analysis_fields(self) -> Dict[str, str]:
        """Return empty dict with all doc_analysis fields."""
        return {
            # Analysis section
            "doc_analysis_is_web_claim": "",
            "doc_analysis_is_physical_claim": "",
            "doc_analysis_claim_scope": "",
            "doc_analysis_confidence": "",
            "doc_analysis_summary": "",
            # Case metadata
            "doc_analysis_case_number": "",
            "doc_analysis_case_title": "",
            "doc_analysis_court_name": "",
            "doc_analysis_jurisdiction_state": "",
            "doc_analysis_jurisdiction_federal_district": "",
            "doc_analysis_is_federal_case": "",
            "doc_analysis_is_class_action": "",
            "doc_analysis_filing_date": "",
            "doc_analysis_laws_cited": "",
            "doc_analysis_plaintiffs": "",
            "doc_analysis_defendants": "",
            "doc_analysis_relief_requested": "",
            "doc_analysis_jury_trial_demanded": "",
            "doc_analysis_doj_guidance_cited": "",
            "doc_analysis_plaintiff_access_date": "",
            "doc_analysis_product_or_service_sought": "",
            # Defendant intelligence
            "doc_analysis_primary_defendant": "",
            "doc_analysis_additional_defendants": "",
            "doc_analysis_websites": "",
            "doc_analysis_industry_inferred": "",
            "doc_analysis_business_description": "",
            "doc_analysis_headquarters_city": "",
            "doc_analysis_headquarters_state": "",
            "doc_analysis_business_size_inferred": "",
            "doc_analysis_tech_stack_platforms": "",
            "doc_analysis_tech_stack_is_ecommerce": "",
            "doc_analysis_tech_stack_other_tech": "",
            "doc_analysis_has_accessibility_widget": "",
            "doc_analysis_overlay_vendor_suspected": "",
            "doc_analysis_has_accessibility_statement": "",
            "doc_analysis_other_accessibility_measures": "",
            "doc_analysis_is_repeat_defendant": "",
            "doc_analysis_prior_litigation_description": "",
            # Technical allegations
            "doc_analysis_digital_channels_mentioned": "",
            "doc_analysis_assistive_tech_used": "",
            "doc_analysis_user_flows_impacted": "",
            "doc_analysis_barriers_count": "",
            "doc_analysis_barriers_summary": "",
            "doc_analysis_wcag_versions": "",
            "doc_analysis_wcag_levels": "",
            "doc_analysis_other_standards": "",
            "doc_analysis_plaintiff_impact_summary": "",
            # Strategic insights - Sales
            "doc_analysis_urgency_level": "",
            "doc_analysis_lead_fit_notes": "",
            "doc_analysis_potential_solution_focus": "",
            # Strategic insights - Marketing
            "doc_analysis_industry_segment": "",
            "doc_analysis_geo_segment": "",
            "doc_analysis_key_message_hooks": "",
            # Strategic insights - Legal
            "doc_analysis_risk_flags": "",
            "doc_analysis_notable_plaintiff_firm": "",
            # Strategic insights - Product
            "doc_analysis_primary_issue_clusters": "",
            "doc_analysis_testing_focus_areas": "",
        }
