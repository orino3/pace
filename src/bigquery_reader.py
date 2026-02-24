"""
BigQuery read and update operations for lawsuit intelligence data.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Union

from google.cloud import bigquery
from google.cloud.exceptions import NotFound

from . import csv_generator

logger = logging.getLogger(__name__)


def read_csv_rows_from_bigquery(
    dataset_id: str,
    table_id: str,
    case_numbers: Optional[List[str]] = None,
    status_filter: Optional[Dict[str, Union[str, List[str]]]] = None,
    limit: Optional[int] = None,
    enrichment_retry_max: Optional[int] = None,
    status_filter_use_or: bool = False,
) -> List[csv_generator.CSVRow]:
    """
    Read CSVRow objects from BigQuery.
    
    Args:
        dataset_id: BigQuery dataset ID
        table_id: BigQuery table ID
        case_numbers: Optional list of case numbers to filter
        status_filter: Optional dict like {"document_download_status_pipeline": "Failed"} 
                       or {"document_download_status_pipeline": ["Failed", "Skipped"]}
                       to filter by multiple status values
        limit: Optional limit on number of records
        enrichment_retry_max: Optional max enrichment_retry value (e.g., 2 to get records with retry < 3)
        status_filter_use_or: If True, use OR logic for multiple status filters (default: False, uses AND)
    
    Returns:
        List of CSVRow objects
    """
    try:
        client = bigquery.Client()
        project_id = client.project
        
        # Build query
        query_parts = [f"SELECT * FROM `{project_id}.{dataset_id}.{table_id}`"]
        where_conditions = []
        status_conditions = []
        
        if case_numbers:
            case_numbers_str = ", ".join([f"'{cn}'" for cn in case_numbers])
            where_conditions.append(f"case_number IN ({case_numbers_str})")
        
        if status_filter:
            for field, value in status_filter.items():
                if isinstance(value, list):
                    # Multiple status values (e.g., ["Failed", "Skipped"])
                    values_str = ", ".join([f"'{v}'" for v in value])
                    status_conditions.append(f"{field} IN ({values_str})")
                else:
                    # Single status value
                    status_conditions.append(f"{field} = '{value}'")
            
            # If using OR logic and multiple status conditions, combine them with OR
            if status_filter_use_or and len(status_conditions) > 1:
                where_conditions.append("(" + " OR ".join(status_conditions) + ")")
            else:
                # Use AND logic (default behavior)
                where_conditions.extend(status_conditions)
        
        if enrichment_retry_max is not None:
            where_conditions.append(f"enrichment_retry < {enrichment_retry_max}")
        
        if where_conditions:
            query_parts.append("WHERE " + " AND ".join(where_conditions))
        
        if limit:
            query_parts.append(f"LIMIT {limit}")
        
        query = " ".join(query_parts)
        logger.debug(f"BigQuery query: {query}")
        
        # Execute query
        query_job = client.query(query)
        results = query_job.result()
        
        # Convert results to CSVRow objects
        csv_rows = []
        for row in results:
            csv_row = _row_to_csv_row(row)
            csv_rows.append(csv_row)
        
        logger.info(f"Read {len(csv_rows)} records from BigQuery {dataset_id}.{table_id}")
        return csv_rows
        
    except Exception as e:
        logger.exception(f"Failed to read from BigQuery: {e}")
        raise


def update_csv_rows_in_bigquery(
    csv_rows: List[csv_generator.CSVRow],
    dataset_id: str,
    table_id: str,
) -> bool:
    """
    Update existing records in BigQuery using MERGE statement.
    
    Uses MERGE to update records based on case_number + filing_date.
    Only updates fields that have changed.
    
    Args:
        csv_rows: List of CSVRow objects to update
        dataset_id: BigQuery dataset ID
        table_id: BigQuery table ID
        
    Returns:
        True if update succeeded, False otherwise
    """
    if not csv_rows:
        logger.info("No rows to update in BigQuery.")
        return True
    
    try:
        client = bigquery.Client()
        project_id = client.project
        
        # Convert CSVRow objects to dicts
        rows_to_update = []
        for row in csv_rows:
            row_dict = row.to_dict()
            # Convert enrichment_retry to int for BigQuery
            if "enrichment_retry" in row_dict:
                try:
                    row_dict["enrichment_retry"] = int(row_dict.get("enrichment_retry", 0))
                except (ValueError, TypeError):
                    row_dict["enrichment_retry"] = 0
            rows_to_update.append(row_dict)
        
        # Use DELETE + INSERT approach for updates
        # This is simpler than MERGE and acceptable for retry scenarios with small batches
        table_ref = client.dataset(dataset_id).table(table_id)
        
        # Build DELETE query for records to update
        # Use a simpler approach: delete by case_number and filing_date pairs
        if csv_rows:
            # Create a list of (case_number, filing_date) tuples
            keys_to_delete = []
            for row in csv_rows:
                if row.case_number and row.filing_date:
                    keys_to_delete.append((row.case_number, row.filing_date))
            
            if keys_to_delete:
                # Delete in batches to avoid query size limits
                batch_size = 50
                for i in range(0, len(keys_to_delete), batch_size):
                    batch_keys = keys_to_delete[i:i + batch_size]
                    conditions = []
                    for case_num, filing_date in batch_keys:
                        # Escape single quotes in case_number
                        case_num_escaped = case_num.replace("'", "''")
                        conditions.append(f"(case_number = '{case_num_escaped}' AND filing_date = DATE('{filing_date}'))")
                    
                    delete_query = f"""
                    DELETE FROM `{project_id}.{dataset_id}.{table_id}`
                    WHERE {' OR '.join(conditions)}
                    """
                    
                    try:
                        client.query(delete_query).result()
                        logger.debug(f"Deleted batch of {len(batch_keys)} existing records")
                    except Exception as e:
                        logger.warning(f"Error deleting existing records: {e}. Proceeding with insert.")
        
        # Insert updated records
        errors = client.insert_rows_json(table_ref, rows_to_update)
        if errors:
            logger.error(f"BigQuery insert errors: {errors}")
            return False
        
        logger.info(f"Successfully updated {len(csv_rows)} records in BigQuery {dataset_id}.{table_id}")
        return True
        
    except Exception as e:
        logger.exception(f"Failed to update BigQuery: {e}")
        return False


def _row_to_csv_row(row: bigquery.Row) -> csv_generator.CSVRow:
    """
    Convert BigQuery Row to CSVRow object.
    
    Args:
        row: BigQuery Row object
        
    Returns:
        CSVRow object
    """
    # Get all field values from the row
    row_dict = dict(row)
    
    # Create CSVRow with all fields
    # Handle None values and type conversions
    def safe_str(value, default=""):
        if value is None:
            return default
        return str(value)
    
    def safe_int(value, default=0):
        if value is None:
            return default
        try:
            return int(value)
        except (ValueError, TypeError):
            return default
    
    return csv_generator.CSVRow(
        case_number=safe_str(row_dict.get("case_number")),
        filing_date=safe_str(row_dict.get("filing_date")),
        defendant_name=safe_str(row_dict.get("defendant_name")),
        court_district=safe_str(row_dict.get("court_district")),
        case_status=safe_str(row_dict.get("case_status")),
        nature_of_suit=safe_str(row_dict.get("nature_of_suit", "")),
        plaintiff_name=safe_str(row_dict.get("plaintiff_name", "")),
        plaintiff_attorney=safe_str(row_dict.get("plaintiff_attorney", "")),
        case_description=safe_str(row_dict.get("case_description", "")),
        pacer_url=safe_str(row_dict.get("pacer_url", "")),
        defendant_website=safe_str(row_dict.get("defendant_website", "")),
        business_industry=safe_str(row_dict.get("business_industry", "")),
        business_sub_industry=safe_str(row_dict.get("business_sub_industry", "")),
        business_state=safe_str(row_dict.get("business_state", "")),
        business_model=safe_str(row_dict.get("business_model", "")),
        company_size=safe_str(row_dict.get("company_size", "")),
        tech_stack=safe_str(row_dict.get("tech_stack", "")),
        contact_email=safe_str(row_dict.get("contact_email", "")),
        enrichment_status=safe_str(row_dict.get("enrichment_status", "")),
        enrichment_failure_reason=safe_str(row_dict.get("enrichment_failure_reason", "")),
        match_confidence_score=safe_str(row_dict.get("match_confidence_score", "")),
        document_download_status=safe_str(row_dict.get("document_download_status", "")),
        document_download_error=safe_str(row_dict.get("document_download_error", "")),
        document_page_count=safe_str(row_dict.get("document_page_count", "")),
        document_file_path=safe_str(row_dict.get("document_file_path", "")),
        doc_analysis_is_web_claim=safe_str(row_dict.get("doc_analysis_is_web_claim", "")),
        doc_analysis_is_physical_claim=safe_str(row_dict.get("doc_analysis_is_physical_claim", "")),
        doc_analysis_claim_scope=safe_str(row_dict.get("doc_analysis_claim_scope", "")),
        doc_analysis_confidence=safe_str(row_dict.get("doc_analysis_confidence", "")),
        doc_analysis_summary=safe_str(row_dict.get("doc_analysis_summary", "")),
        doc_analysis_case_number=safe_str(row_dict.get("doc_analysis_case_number", "")),
        doc_analysis_case_title=safe_str(row_dict.get("doc_analysis_case_title", "")),
        doc_analysis_court_name=safe_str(row_dict.get("doc_analysis_court_name", "")),
        doc_analysis_jurisdiction_state=safe_str(row_dict.get("doc_analysis_jurisdiction_state", "")),
        doc_analysis_jurisdiction_federal_district=safe_str(row_dict.get("doc_analysis_jurisdiction_federal_district", "")),
        doc_analysis_is_federal_case=safe_str(row_dict.get("doc_analysis_is_federal_case", "")),
        doc_analysis_is_class_action=safe_str(row_dict.get("doc_analysis_is_class_action", "")),
        doc_analysis_filing_date=safe_str(row_dict.get("doc_analysis_filing_date", "")),
        doc_analysis_laws_cited=safe_str(row_dict.get("doc_analysis_laws_cited", "")),
        doc_analysis_plaintiffs=safe_str(row_dict.get("doc_analysis_plaintiffs", "")),
        doc_analysis_defendants=safe_str(row_dict.get("doc_analysis_defendants", "")),
        doc_analysis_relief_requested=safe_str(row_dict.get("doc_analysis_relief_requested", "")),
        doc_analysis_jury_trial_demanded=safe_str(row_dict.get("doc_analysis_jury_trial_demanded", "")),
        doc_analysis_doj_guidance_cited=safe_str(row_dict.get("doc_analysis_doj_guidance_cited", "")),
        doc_analysis_plaintiff_access_date=safe_str(row_dict.get("doc_analysis_plaintiff_access_date", "")),
        doc_analysis_product_or_service_sought=safe_str(row_dict.get("doc_analysis_product_or_service_sought", "")),
        doc_analysis_primary_defendant=safe_str(row_dict.get("doc_analysis_primary_defendant", "")),
        doc_analysis_additional_defendants=safe_str(row_dict.get("doc_analysis_additional_defendants", "")),
        doc_analysis_websites=safe_str(row_dict.get("doc_analysis_websites", "")),
        doc_analysis_industry_inferred=safe_str(row_dict.get("doc_analysis_industry_inferred", "")),
        doc_analysis_business_description=safe_str(row_dict.get("doc_analysis_business_description", "")),
        doc_analysis_headquarters_city=safe_str(row_dict.get("doc_analysis_headquarters_city", "")),
        doc_analysis_headquarters_state=safe_str(row_dict.get("doc_analysis_headquarters_state", "")),
        doc_analysis_business_size_inferred=safe_str(row_dict.get("doc_analysis_business_size_inferred", "")),
        doc_analysis_tech_stack_platforms=safe_str(row_dict.get("doc_analysis_tech_stack_platforms", "")),
        doc_analysis_tech_stack_is_ecommerce=safe_str(row_dict.get("doc_analysis_tech_stack_is_ecommerce", "")),
        doc_analysis_tech_stack_other_tech=safe_str(row_dict.get("doc_analysis_tech_stack_other_tech", "")),
        doc_analysis_has_accessibility_widget=safe_str(row_dict.get("doc_analysis_has_accessibility_widget", "")),
        doc_analysis_overlay_vendor_suspected=safe_str(row_dict.get("doc_analysis_overlay_vendor_suspected", "")),
        doc_analysis_has_accessibility_statement=safe_str(row_dict.get("doc_analysis_has_accessibility_statement", "")),
        doc_analysis_other_accessibility_measures=safe_str(row_dict.get("doc_analysis_other_accessibility_measures", "")),
        doc_analysis_is_repeat_defendant=safe_str(row_dict.get("doc_analysis_is_repeat_defendant", "")),
        doc_analysis_prior_litigation_description=safe_str(row_dict.get("doc_analysis_prior_litigation_description", "")),
        doc_analysis_digital_channels_mentioned=safe_str(row_dict.get("doc_analysis_digital_channels_mentioned", "")),
        doc_analysis_assistive_tech_used=safe_str(row_dict.get("doc_analysis_assistive_tech_used", "")),
        doc_analysis_user_flows_impacted=safe_str(row_dict.get("doc_analysis_user_flows_impacted", "")),
        doc_analysis_barriers_count=safe_str(row_dict.get("doc_analysis_barriers_count", "")),
        doc_analysis_barriers_summary=safe_str(row_dict.get("doc_analysis_barriers_summary", "")),
        doc_analysis_wcag_versions=safe_str(row_dict.get("doc_analysis_wcag_versions", "")),
        doc_analysis_wcag_levels=safe_str(row_dict.get("doc_analysis_wcag_levels", "")),
        doc_analysis_other_standards=safe_str(row_dict.get("doc_analysis_other_standards", "")),
        doc_analysis_plaintiff_impact_summary=safe_str(row_dict.get("doc_analysis_plaintiff_impact_summary", "")),
        doc_analysis_urgency_level=safe_str(row_dict.get("doc_analysis_urgency_level", "")),
        doc_analysis_lead_fit_notes=safe_str(row_dict.get("doc_analysis_lead_fit_notes", "")),
        doc_analysis_potential_solution_focus=safe_str(row_dict.get("doc_analysis_potential_solution_focus", "")),
        doc_analysis_industry_segment=safe_str(row_dict.get("doc_analysis_industry_segment", "")),
        doc_analysis_geo_segment=safe_str(row_dict.get("doc_analysis_geo_segment", "")),
        doc_analysis_key_message_hooks=safe_str(row_dict.get("doc_analysis_key_message_hooks", "")),
        doc_analysis_risk_flags=safe_str(row_dict.get("doc_analysis_risk_flags", "")),
        doc_analysis_notable_plaintiff_firm=safe_str(row_dict.get("doc_analysis_notable_plaintiff_firm", "")),
        doc_analysis_primary_issue_clusters=safe_str(row_dict.get("doc_analysis_primary_issue_clusters", "")),
        doc_analysis_testing_focus_areas=safe_str(row_dict.get("doc_analysis_testing_focus_areas", "")),
        accessibility_score=safe_str(row_dict.get("accessibility_score", "")),
        accessibility_violations=safe_str(row_dict.get("accessibility_violations", "")),
        top_violations=safe_str(row_dict.get("top_violations", "")),
        pacer_scraper_status=safe_str(row_dict.get("pacer_scraper_status", "Success")),
        document_download_status_pipeline=safe_str(row_dict.get("document_download_status_pipeline", "Skipped")),
        pdf_analysis_status=safe_str(row_dict.get("pdf_analysis_status", "Skipped")),
        llm_enrichment_status_pipeline=safe_str(row_dict.get("llm_enrichment_status_pipeline", "Skipped")),
        csv_generation_status=safe_str(row_dict.get("csv_generation_status", "Success")),
        processing_date=safe_str(row_dict.get("processing_date")),
        enrichment_retry=safe_int(row_dict.get("enrichment_retry"), 0),
        state_confidence=safe_str(row_dict.get("state_confidence", "")),
        initial_business_states=safe_str(row_dict.get("initial_business_states", "")),
        raw_payload_path=safe_str(row_dict.get("raw_payload_path", "")),
        website_reasoning=safe_str(row_dict.get("website_reasoning", "")),
        operating_state_note=safe_str(row_dict.get("operating_state_note", "")),
        company_size_note=safe_str(row_dict.get("company_size_note", "")),
        contact_email_note=safe_str(row_dict.get("contact_email_note", "")),
        tech_stack_note=safe_str(row_dict.get("tech_stack_note", "")),
        verification_flags=safe_str(row_dict.get("verification_flags", "")),
        website_finder_raw=safe_str(row_dict.get("website_finder_raw", "")),
    )

