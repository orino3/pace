"""
Data converters between CSVRow (BigQuery format) and domain models.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

from . import csv_generator, llm_enricher, pacer_scraper


class DataConverter:
    """Converts between CSVRow and domain models."""
    
    @staticmethod
    def csv_row_to_case_record(csv_row: csv_generator.CSVRow) -> pacer_scraper.CaseRecord:
        """
        Convert CSVRow to CaseRecord.
        
        Args:
            csv_row: CSVRow object from BigQuery
            
        Returns:
            CaseRecord object
        """
        # Parse filing_date from string (YYYY-MM-DD format)
        filing_date = datetime.now(timezone.utc)
        if csv_row.filing_date:
            try:
                filing_date = datetime.fromisoformat(csv_row.filing_date).replace(tzinfo=timezone.utc)
            except (ValueError, AttributeError):
                # Fallback to current date if parsing fails
                pass
        
        # Parse initial_business_states from string
        initial_states = []
        if csv_row.initial_business_states:
            # Format: "NY | CA | TX" or just "NY"
            states = csv_row.initial_business_states.split("|")
            initial_states = [s.strip() for s in states if s.strip()]
        
        # Parse raw_payload_path
        raw_payload_path = None
        if csv_row.raw_payload_path:
            try:
                raw_payload_path = Path(csv_row.raw_payload_path)
            except (ValueError, TypeError):
                pass
        
        return pacer_scraper.CaseRecord(
            case_number=csv_row.case_number,
            filing_date=filing_date,
            defendant_name=csv_row.defendant_name,
            court_district=csv_row.court_district,
            case_status=csv_row.case_status,
            nature_of_suit=csv_row.nature_of_suit or None,
            plaintiff_name=csv_row.plaintiff_name or None,
            plaintiff_attorney=csv_row.plaintiff_attorney or None,
            case_description=csv_row.case_description or None,
            pacer_url=csv_row.pacer_url or None,
            initial_business_states=initial_states,
            raw_payload_path=raw_payload_path,
        )
    
    @staticmethod
    def csv_row_to_case_batch(
        csv_rows: List[csv_generator.CSVRow],
        generated_at: Optional[datetime] = None,
    ) -> pacer_scraper.CaseBatch:
        """
        Convert list of CSVRow to CaseBatch.
        
        Args:
            csv_rows: List of CSVRow objects
            generated_at: Optional timestamp for batch generation
            
        Returns:
            CaseBatch object
        """
        records = [DataConverter.csv_row_to_case_record(row) for row in csv_rows]
        return pacer_scraper.CaseBatch(
            records=records,
            generated_at=generated_at or datetime.now(timezone.utc),
            source_cursor=None,
        )
    
    @staticmethod
    def update_csv_row_from_download_result(
        csv_row: csv_generator.CSVRow,
        download_result: Any,
        status: str,
        increment_retry: bool = False,
    ) -> csv_generator.CSVRow:
        """
        Update CSVRow with download result and status.
        
        Args:
            csv_row: CSVRow to update
            download_result: Download result object or dict
            status: New status ("Success" or "Failed")
            increment_retry: If True and status is "Failed", increment enrichment_retry
            
        Returns:
            Updated CSVRow
        """
        # Extract download result fields
        if download_result:
            if hasattr(download_result, 'success'):
                csv_row.document_download_status = "Success" if download_result.success else ("Skipped" if download_result.skipped_reason else "Failed")
                csv_row.document_download_error = getattr(download_result, 'error_message', None) or getattr(download_result, 'skipped_reason', None) or ""
                csv_row.document_page_count = str(getattr(download_result, 'page_count', None) or "")
                csv_row.document_file_path = getattr(download_result, 'gcs_path', None) or getattr(download_result, 'file_path', None) or ""
            elif isinstance(download_result, dict):
                csv_row.document_download_status = "Success" if download_result.get('success') else ("Skipped" if download_result.get('skipped_reason') else "Failed")
                csv_row.document_download_error = download_result.get('error_message') or download_result.get('skipped_reason') or ""
                csv_row.document_page_count = str(download_result.get('page_count', ""))
                csv_row.document_file_path = download_result.get('gcs_path') or download_result.get('file_path') or ""
        
        # Update pipeline status
        csv_row.document_download_status_pipeline = status
        
        # Update retry counter if needed
        if increment_retry and status == "Failed" and csv_row.enrichment_retry < 3:
            csv_row.enrichment_retry += 1
        
        return csv_row
    
    @staticmethod
    def update_csv_row_from_doc_analysis(
        csv_row: csv_generator.CSVRow,
        doc_analysis: Dict[str, Any],
        status: str,
        increment_retry: bool = False,
    ) -> csv_generator.CSVRow:
        """
        Update CSVRow with PDF analysis result and status.
        
        Args:
            csv_row: CSVRow to update
            doc_analysis: PDF analysis result dict
            status: New status ("Success" or "Failed")
            increment_retry: If True and status is "Failed", increment enrichment_retry
            
        Returns:
            Updated CSVRow
        """
        if not doc_analysis or not isinstance(doc_analysis, dict):
            csv_row.pdf_analysis_status = status
            if increment_retry and status == "Failed" and csv_row.enrichment_retry < 3:
                csv_row.enrichment_retry += 1
            return csv_row
        
        # Extract analysis section
        analysis = doc_analysis.get("analysis", {})
        csv_row.doc_analysis_is_web_claim = str(analysis.get("is_web_accessibility_claim", ""))
        csv_row.doc_analysis_is_physical_claim = str(analysis.get("is_physical_access_claim", ""))
        csv_row.doc_analysis_claim_scope = str(analysis.get("claim_scope", ""))
        csv_row.doc_analysis_confidence = str(analysis.get("confidence_score", ""))
        csv_row.doc_analysis_summary = str(analysis.get("summary_reasoning", ""))
        
        # Extract case metadata
        case_metadata = doc_analysis.get("case_metadata", {})
        csv_row.doc_analysis_case_number = str(case_metadata.get("case_number", ""))
        csv_row.doc_analysis_case_title = str(case_metadata.get("case_title", ""))
        csv_row.doc_analysis_court_name = str(case_metadata.get("court_name", ""))
        csv_row.doc_analysis_jurisdiction_state = str(case_metadata.get("jurisdiction_state", ""))
        csv_row.doc_analysis_jurisdiction_federal_district = str(case_metadata.get("jurisdiction_federal_district", ""))
        csv_row.doc_analysis_is_federal_case = str(case_metadata.get("is_federal_case", ""))
        csv_row.doc_analysis_is_class_action = str(case_metadata.get("is_class_action", ""))
        csv_row.doc_analysis_filing_date = str(case_metadata.get("filing_date", ""))
        csv_row.doc_analysis_laws_cited = " | ".join(case_metadata.get("laws_cited", []))
        csv_row.doc_analysis_plaintiffs = " | ".join([str(p.get("name", "")) for p in case_metadata.get("plaintiffs", []) if isinstance(p, dict)])
        csv_row.doc_analysis_defendants = " | ".join([str(d.get("name", "")) for d in case_metadata.get("defendants", []) if isinstance(d, dict)])
        csv_row.doc_analysis_relief_requested = " | ".join(case_metadata.get("relief_requested", []))
        csv_row.doc_analysis_jury_trial_demanded = str(case_metadata.get("jury_trial_demanded", ""))
        csv_row.doc_analysis_doj_guidance_cited = str(case_metadata.get("doj_guidance_cited", ""))
        csv_row.doc_analysis_plaintiff_access_date = str(case_metadata.get("plaintiff_access_date", ""))
        csv_row.doc_analysis_product_or_service_sought = str(case_metadata.get("product_or_service_sought", ""))
        
        # Extract defendant intelligence
        defendant_intel = doc_analysis.get("defendant_intelligence", {})
        csv_row.doc_analysis_primary_defendant = str(defendant_intel.get("primary_defendant_name", ""))
        csv_row.doc_analysis_additional_defendants = " | ".join(defendant_intel.get("additional_defendants", []))
        csv_row.doc_analysis_websites = " | ".join(defendant_intel.get("websites", []))
        csv_row.doc_analysis_industry_inferred = str(defendant_intel.get("industry_inferred", ""))
        csv_row.doc_analysis_business_description = str(defendant_intel.get("business_description", ""))
        csv_row.doc_analysis_headquarters_city = str(defendant_intel.get("headquarters_city", ""))
        csv_row.doc_analysis_headquarters_state = str(defendant_intel.get("headquarters_state", ""))
        csv_row.doc_analysis_business_size_inferred = str(defendant_intel.get("business_size_inferred", ""))
        
        # Extract tech stack
        tech_stack = defendant_intel.get("tech_stack", {})
        csv_row.doc_analysis_tech_stack_platforms = " | ".join(tech_stack.get("platforms", []))
        csv_row.doc_analysis_tech_stack_is_ecommerce = str(tech_stack.get("is_ecommerce", ""))
        csv_row.doc_analysis_tech_stack_other_tech = " | ".join(tech_stack.get("other_tech", []))
        
        # Extract accessibility measures
        accessibility_measures = defendant_intel.get("existing_accessibility_measures", {})
        csv_row.doc_analysis_has_accessibility_widget = str(accessibility_measures.get("has_accessibility_widget_or_overlay", ""))
        csv_row.doc_analysis_overlay_vendor_suspected = str(accessibility_measures.get("overlay_vendor_suspected", ""))
        csv_row.doc_analysis_has_accessibility_statement = str(accessibility_measures.get("has_accessibility_statement", ""))
        csv_row.doc_analysis_other_accessibility_measures = str(accessibility_measures.get("other_measures", ""))
        
        # Extract prior litigation
        prior_litigation = defendant_intel.get("prior_litigation_mentioned", {})
        csv_row.doc_analysis_is_repeat_defendant = str(prior_litigation.get("is_repeat_defendant_mentioned", ""))
        csv_row.doc_analysis_prior_litigation_description = str(prior_litigation.get("description", ""))
        
        # Extract technical allegations
        tech_allegations = doc_analysis.get("technical_allegations", {})
        csv_row.doc_analysis_digital_channels_mentioned = " | ".join(tech_allegations.get("digital_channels_mentioned", []))
        csv_row.doc_analysis_assistive_tech_used = " | ".join(tech_allegations.get("assistive_tech_used", []))
        csv_row.doc_analysis_user_flows_impacted = " | ".join(tech_allegations.get("user_flows_impacted", []))
        
        barriers = tech_allegations.get("barriers", [])
        csv_row.doc_analysis_barriers_count = str(len(barriers) if isinstance(barriers, list) else 0)
        
        # Create barriers summary (first 3)
        if isinstance(barriers, list) and barriers:
            barrier_excerpts = []
            for barrier in barriers[:3]:
                if isinstance(barrier, dict):
                    excerpt = barrier.get("verbatim_excerpt") or barrier.get("normalized_label") or ""
                    if excerpt:
                        barrier_excerpts.append(str(excerpt)[:100])
            csv_row.doc_analysis_barriers_summary = " | ".join(barrier_excerpts)
        
        # Extract standards
        standards = tech_allegations.get("standards_cited", {})
        csv_row.doc_analysis_wcag_versions = " | ".join(standards.get("wcag_versions", []))
        csv_row.doc_analysis_wcag_levels = " | ".join(standards.get("wcag_levels", []))
        csv_row.doc_analysis_other_standards = " | ".join(standards.get("other_standards", []))
        csv_row.doc_analysis_plaintiff_impact_summary = str(tech_allegations.get("plaintiff_impact_summary", ""))
        
        # Extract strategic insights
        strategic = doc_analysis.get("strategic_insights", {})
        sales = strategic.get("sales", {})
        csv_row.doc_analysis_urgency_level = str(sales.get("urgency_level", ""))
        csv_row.doc_analysis_lead_fit_notes = str(sales.get("lead_fit_notes", ""))
        csv_row.doc_analysis_potential_solution_focus = " | ".join(sales.get("potential_solution_focus", []))
        
        marketing = strategic.get("marketing", {})
        csv_row.doc_analysis_industry_segment = str(marketing.get("industry_segment", ""))
        csv_row.doc_analysis_geo_segment = str(marketing.get("geo_segment", ""))
        csv_row.doc_analysis_key_message_hooks = " | ".join(marketing.get("key_message_hooks", []))
        
        legal = strategic.get("legal", {})
        csv_row.doc_analysis_risk_flags = " | ".join(legal.get("risk_flags", []))
        csv_row.doc_analysis_notable_plaintiff_firm = str(legal.get("notable_plaintiff_firm", ""))
        
        product = strategic.get("product", {})
        csv_row.doc_analysis_primary_issue_clusters = " | ".join(product.get("primary_issue_clusters", []))
        csv_row.doc_analysis_testing_focus_areas = " | ".join(product.get("testing_focus_areas", []))
        
        # Update pipeline status
        csv_row.pdf_analysis_status = status
        
        # Update retry counter if needed
        if increment_retry and status == "Failed" and csv_row.enrichment_retry < 3:
            csv_row.enrichment_retry += 1
        
        return csv_row
    
    @staticmethod
    def update_csv_row_from_enrichment(
        csv_row: csv_generator.CSVRow,
        enrichment: llm_enricher.EnrichmentRecord,
        status: str,
        increment_retry: bool = True,
    ) -> csv_generator.CSVRow:
        """
        Update CSVRow with enrichment result and status.
        
        Args:
            csv_row: CSVRow to update
            enrichment: Enrichment record
            status: New status ("Success" or "Failed")
            increment_retry: If True, always increment enrichment_retry (default: True for enrichment)
            
        Returns:
            Updated CSVRow
        """
        if enrichment:
            csv_row.defendant_website = enrichment.domain or ""
            csv_row.business_industry = enrichment.industry.primary if enrichment.industry else ""
            csv_row.business_sub_industry = enrichment.industry.sub_industry if enrichment.industry else ""
            csv_row.business_model = enrichment.industry.business_model if enrichment.industry else ""
            csv_row.business_state = enrichment.operating_state or ""
            csv_row.state_confidence = str(enrichment.state_confidence) if enrichment.state_confidence is not None else ""
            csv_row.company_size = enrichment.company_size or ""
            csv_row.tech_stack = enrichment.tech_stack or ""
            csv_row.contact_email = enrichment.contact_email or ""
            csv_row.enrichment_status = enrichment.enrichment_status
            csv_row.enrichment_failure_reason = enrichment.enrichment_failure_reason or ""
            csv_row.match_confidence_score = str(enrichment.match_confidence_score) if enrichment.match_confidence_score is not None else ""
            
            # Update metadata fields
            csv_row.website_reasoning = enrichment.metadata.get("website_reasoning", "")
            csv_row.operating_state_note = enrichment.metadata.get("operating_state_note", "")
            csv_row.company_size_note = enrichment.metadata.get("company_size_note", "")
            csv_row.contact_email_note = enrichment.metadata.get("contact_email_note", "")
            csv_row.tech_stack_note = enrichment.metadata.get("tech_stack_note", "")
            csv_row.verification_flags = enrichment.metadata.get("verification_flags", "")
            csv_row.website_finder_raw = enrichment.metadata.get("website_finder_raw", "")
        
        # Update pipeline status
        csv_row.llm_enrichment_status_pipeline = status
        
        # Update retry counter (always increment for enrichment)
        if increment_retry and csv_row.enrichment_retry < 3:
            csv_row.enrichment_retry += 1
        
        return csv_row

