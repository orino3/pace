"""
BigQuery upload functionality for lawsuit intelligence data.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from google.cloud import bigquery
from google.cloud.exceptions import NotFound

from . import csv_generator

logger = logging.getLogger(__name__)


def upload_to_bigquery(
    csv_rows: List[csv_generator.CSVRow],
    dataset_id: str,
    table_id: str,
) -> bool:
    """
    Upload CSV rows to BigQuery table.
    
    Only inserts new records. If a record with the same case_number and filing_date
    exists, it will be skipped (no updates).
    
    Project ID is automatically detected from the service account credentials.
    
    Args:
        csv_rows: List of CSVRow objects to upload
        dataset_id: BigQuery dataset ID
        table_id: BigQuery table ID
        
    Returns:
        True if upload succeeded, False otherwise
    """
    if bigquery is None:
        logger.error("google-cloud-bigquery not installed. Install with: pip install google-cloud-bigquery")
        return False
    
    if not csv_rows:
        logger.info("No rows to upload to BigQuery.")
        return True
    
    try:
        # Initialize client without explicit project - uses service account project
        client = bigquery.Client()
        project_id = client.project
        logger.debug(f"Using BigQuery project: {project_id}")
        
        table_ref = client.dataset(dataset_id).table(table_id)
        
        # Check if table exists, create if not
        try:
            client.get_table(table_ref)
        except NotFound:
            logger.info(f"Table {dataset_id}.{table_id} does not exist. Creating...")
            _create_table(client, dataset_id, table_id)
        
        # Convert CSVRow objects to dicts
        rows_to_insert = []
        for row in csv_rows:
            row_dict = row.to_dict()
            # Convert enrichment_retry to int for BigQuery
            if "enrichment_retry" in row_dict:
                try:
                    row_dict["enrichment_retry"] = int(row_dict.get("enrichment_retry", 0))
                except (ValueError, TypeError):
                    row_dict["enrichment_retry"] = 0
            # Convert date strings to date objects for BigQuery DATE fields
            # BigQuery expects date strings in YYYY-MM-DD format or date objects
            # Our strings are already in YYYY-MM-DD format, so we can leave them as strings
            rows_to_insert.append(row_dict)
        
        # Query existing records to avoid duplicates
        # Use case_number and filing_date as unique identifier
        existing_query = f"""
        SELECT case_number, filing_date
        FROM `{project_id}.{dataset_id}.{table_id}`
        """
        
        try:
            existing_results = client.query(existing_query).result()
            existing_keys = {(row.case_number, row.filing_date) for row in existing_results}
        except Exception as e:
            logger.warning(f"Error querying existing records: {e}. Proceeding with insert.")
            existing_keys = set()
        
        # Filter out existing records
        new_rows = []
        for row_dict in rows_to_insert:
            key = (row_dict.get("case_number"), row_dict.get("filing_date"))
            if key not in existing_keys:
                new_rows.append(row_dict)
            else:
                logger.debug(f"Skipping duplicate record: {row_dict.get('case_number')} - {row_dict.get('filing_date')}")
        
        if not new_rows:
            logger.info("All records already exist in BigQuery. No new records to insert.")
            return True
        
        # Insert new rows
        errors = client.insert_rows_json(table_ref, new_rows)
        if errors:
            logger.error(f"BigQuery insert errors: {errors}")
            return False
        
        logger.info(f"Successfully uploaded {len(new_rows)} new records to BigQuery {dataset_id}.{table_id}")
        return True
        
    except Exception as e:
        logger.exception(f"Failed to upload to BigQuery: {e}")
        return False


def _create_table(client: bigquery.Client, dataset_id: str, table_id: str) -> None:
    """Create BigQuery table with appropriate schema."""
    
    schema = [
        bigquery.SchemaField("case_number", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("filing_date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("defendant_name", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("court_district", "STRING"),
        bigquery.SchemaField("case_status", "STRING"),
        bigquery.SchemaField("nature_of_suit", "STRING"),
        bigquery.SchemaField("plaintiff_name", "STRING"),
        bigquery.SchemaField("plaintiff_attorney", "STRING"),
        bigquery.SchemaField("case_description", "STRING"),
        bigquery.SchemaField("pacer_url", "STRING"),
        bigquery.SchemaField("defendant_website", "STRING"),
        bigquery.SchemaField("business_industry", "STRING"),
        bigquery.SchemaField("business_sub_industry", "STRING"),
        bigquery.SchemaField("business_state", "STRING"),
        bigquery.SchemaField("business_model", "STRING"),
        bigquery.SchemaField("company_size", "STRING"),
        bigquery.SchemaField("tech_stack", "STRING"),
        bigquery.SchemaField("contact_email", "STRING"),
        bigquery.SchemaField("enrichment_status", "STRING"),
        bigquery.SchemaField("enrichment_failure_reason", "STRING"),
        bigquery.SchemaField("match_confidence_score", "STRING"),
        bigquery.SchemaField("document_download_status", "STRING"),
        bigquery.SchemaField("document_download_error", "STRING"),
        bigquery.SchemaField("document_page_count", "STRING"),
        bigquery.SchemaField("document_file_path", "STRING"),
        bigquery.SchemaField("doc_analysis_is_web_claim", "STRING"),
        bigquery.SchemaField("doc_analysis_is_physical_claim", "STRING"),
        bigquery.SchemaField("doc_analysis_claim_scope", "STRING"),
        bigquery.SchemaField("doc_analysis_confidence", "STRING"),
        bigquery.SchemaField("doc_analysis_summary", "STRING"),
        bigquery.SchemaField("doc_analysis_case_number", "STRING"),
        bigquery.SchemaField("doc_analysis_case_title", "STRING"),
        bigquery.SchemaField("doc_analysis_court_name", "STRING"),
        bigquery.SchemaField("doc_analysis_jurisdiction_state", "STRING"),
        bigquery.SchemaField("doc_analysis_jurisdiction_federal_district", "STRING"),
        bigquery.SchemaField("doc_analysis_is_federal_case", "STRING"),
        bigquery.SchemaField("doc_analysis_is_class_action", "STRING"),
        bigquery.SchemaField("doc_analysis_filing_date", "STRING"),
        bigquery.SchemaField("doc_analysis_laws_cited", "STRING"),
        bigquery.SchemaField("doc_analysis_plaintiffs", "STRING"),
        bigquery.SchemaField("doc_analysis_defendants", "STRING"),
        bigquery.SchemaField("doc_analysis_relief_requested", "STRING"),
        bigquery.SchemaField("doc_analysis_jury_trial_demanded", "STRING"),
        bigquery.SchemaField("doc_analysis_doj_guidance_cited", "STRING"),
        bigquery.SchemaField("doc_analysis_plaintiff_access_date", "STRING"),
        bigquery.SchemaField("doc_analysis_product_or_service_sought", "STRING"),
        bigquery.SchemaField("doc_analysis_primary_defendant", "STRING"),
        bigquery.SchemaField("doc_analysis_additional_defendants", "STRING"),
        bigquery.SchemaField("doc_analysis_websites", "STRING"),
        bigquery.SchemaField("doc_analysis_industry_inferred", "STRING"),
        bigquery.SchemaField("doc_analysis_business_description", "STRING"),
        bigquery.SchemaField("doc_analysis_headquarters_city", "STRING"),
        bigquery.SchemaField("doc_analysis_headquarters_state", "STRING"),
        bigquery.SchemaField("doc_analysis_business_size_inferred", "STRING"),
        bigquery.SchemaField("doc_analysis_tech_stack_platforms", "STRING"),
        bigquery.SchemaField("doc_analysis_tech_stack_is_ecommerce", "STRING"),
        bigquery.SchemaField("doc_analysis_tech_stack_other_tech", "STRING"),
        bigquery.SchemaField("doc_analysis_has_accessibility_widget", "STRING"),
        bigquery.SchemaField("doc_analysis_overlay_vendor_suspected", "STRING"),
        bigquery.SchemaField("doc_analysis_has_accessibility_statement", "STRING"),
        bigquery.SchemaField("doc_analysis_other_accessibility_measures", "STRING"),
        bigquery.SchemaField("doc_analysis_is_repeat_defendant", "STRING"),
        bigquery.SchemaField("doc_analysis_prior_litigation_description", "STRING"),
        bigquery.SchemaField("doc_analysis_digital_channels_mentioned", "STRING"),
        bigquery.SchemaField("doc_analysis_assistive_tech_used", "STRING"),
        bigquery.SchemaField("doc_analysis_user_flows_impacted", "STRING"),
        bigquery.SchemaField("doc_analysis_barriers_count", "STRING"),
        bigquery.SchemaField("doc_analysis_barriers_summary", "STRING"),
        bigquery.SchemaField("doc_analysis_wcag_versions", "STRING"),
        bigquery.SchemaField("doc_analysis_wcag_levels", "STRING"),
        bigquery.SchemaField("doc_analysis_other_standards", "STRING"),
        bigquery.SchemaField("doc_analysis_plaintiff_impact_summary", "STRING"),
        bigquery.SchemaField("doc_analysis_urgency_level", "STRING"),
        bigquery.SchemaField("doc_analysis_lead_fit_notes", "STRING"),
        bigquery.SchemaField("doc_analysis_potential_solution_focus", "STRING"),
        bigquery.SchemaField("doc_analysis_industry_segment", "STRING"),
        bigquery.SchemaField("doc_analysis_geo_segment", "STRING"),
        bigquery.SchemaField("doc_analysis_key_message_hooks", "STRING"),
        bigquery.SchemaField("doc_analysis_risk_flags", "STRING"),
        bigquery.SchemaField("doc_analysis_notable_plaintiff_firm", "STRING"),
        bigquery.SchemaField("doc_analysis_primary_issue_clusters", "STRING"),
        bigquery.SchemaField("doc_analysis_testing_focus_areas", "STRING"),
        bigquery.SchemaField("accessibility_score", "STRING"),
        bigquery.SchemaField("accessibility_violations", "STRING"),
        bigquery.SchemaField("top_violations", "STRING"),
        bigquery.SchemaField("pacer_scraper_status", "STRING"),
        bigquery.SchemaField("document_download_status_pipeline", "STRING"),
        bigquery.SchemaField("pdf_analysis_status", "STRING"),
        bigquery.SchemaField("llm_enrichment_status_pipeline", "STRING"),
        bigquery.SchemaField("csv_generation_status", "STRING"),
        bigquery.SchemaField("processing_date", "DATE"),
        bigquery.SchemaField("enrichment_retry", "INTEGER", mode="NULLABLE"),
        bigquery.SchemaField("state_confidence", "STRING"),
        bigquery.SchemaField("initial_business_states", "STRING"),
        bigquery.SchemaField("raw_payload_path", "STRING"),
        bigquery.SchemaField("website_reasoning", "STRING"),
        bigquery.SchemaField("operating_state_note", "STRING"),
        bigquery.SchemaField("company_size_note", "STRING"),
        bigquery.SchemaField("contact_email_note", "STRING"),
        bigquery.SchemaField("tech_stack_note", "STRING"),
        bigquery.SchemaField("verification_flags", "STRING"),
        bigquery.SchemaField("website_finder_raw", "STRING"),
    ]
    
    table = bigquery.Table(client.dataset(dataset_id).table(table_id), schema=schema)
    table = client.create_table(table)
    logger.info(f"Created BigQuery table {dataset_id}.{table_id}")

