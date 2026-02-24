"""
Retry/reprocessing component for failed pipeline stages.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

from . import (
    bigquery_reader,
    cost_tracker,
    csv_generator,
    data_converters,
    pacer_scraper,
    stage_processors,
)


@dataclass
class RetryConfig:
    """Configuration for retry processor."""
    
    dataset_id: str
    table_id: str
    output_dir: Path
    prompts_path: Optional[Path] = None
    max_enrichment_concurrency: int = 50
    max_pdf_analysis_concurrency: int = 50
    upload_downloads_to_gcs: bool = True
    gcs_bucket_name: Optional[str] = None
    process_download: bool = False
    process_pdf_analysis: bool = False
    process_enrichment: bool = False
    case_numbers: Optional[List[str]] = None
    limit: Optional[int] = None
    skip_doc_analysis: bool = False


@dataclass
class RetryResult:
    """Result from retry processing."""
    
    records_processed: int = 0
    download_successful: int = 0
    download_failed: int = 0
    pdf_analysis_successful: int = 0
    pdf_analysis_failed: int = 0
    enrichment_successful: int = 0
    enrichment_failed: int = 0
    records_updated: int = 0
    errors: List[str] = field(default_factory=list)


class RetryProcessor:
    """
    Processes failed pipeline stages for records in BigQuery.
    """
    
    MAX_RETRY_LIMIT = 3
    
    def __init__(self, config: RetryConfig):
        self.config = config
        self.logger = logging.getLogger(self.__class__.__name__)
        self.cost_tracker = cost_tracker.CostTracker(run_date=date.today())
        
        # Initialize processors
        self.download_processor = stage_processors.DocumentDownloadProcessor()
        self.pdf_processor = stage_processors.PDFAnalysisProcessor()
        self.enrichment_processor = stage_processors.EnrichmentProcessor()
        
        # Create output directory
        self.config.output_dir.mkdir(parents=True, exist_ok=True)
    
    def _create_processor_config(self) -> stage_processors.StageProcessorConfig:
        """Create shared processor configuration."""
        return stage_processors.StageProcessorConfig(
            output_dir=self.config.output_dir,
            prompts_path=self.config.prompts_path,
            max_enrichment_concurrency=self.config.max_enrichment_concurrency,
            max_pdf_analysis_concurrency=self.config.max_pdf_analysis_concurrency,
            upload_downloads_to_gcs=self.config.upload_downloads_to_gcs,
            gcs_bucket_name=self.config.gcs_bucket_name,
            cost_tracker=self.cost_tracker,
            logger=self.logger,
            skip_doc_analysis=self.config.skip_doc_analysis,
        )
    
    def _update_retry_counter(
        self,
        csv_row: csv_generator.CSVRow,
        stage: str,
        success: bool,
    ) -> csv_generator.CSVRow:
        """
        Update enrichment_retry counter based on stage and result.
        
        Args:
            csv_row: CSVRow to update
            stage: Stage name ("document_download", "pdf_analysis", "enrichment")
            success: Whether processing succeeded
        
        Returns:
            Updated CSVRow
        """
        if csv_row.enrichment_retry >= self.MAX_RETRY_LIMIT:
            return csv_row  # Already at max retry limit
        
        if stage == "enrichment":
            # Always increment for enrichment (tracks enrichment attempts)
            csv_row.enrichment_retry += 1
            self.logger.debug(
                f"Incremented retry counter for {csv_row.case_number} (enrichment): "
                f"{csv_row.enrichment_retry - 1} -> {csv_row.enrichment_retry}"
            )
        elif not success:
            # Increment for failures in other stages
            csv_row.enrichment_retry += 1
            self.logger.debug(
                f"Incremented retry counter for {csv_row.case_number} ({stage} failed): "
                f"{csv_row.enrichment_retry - 1} -> {csv_row.enrichment_retry}"
            )
        
        return csv_row
    
    def process(self) -> RetryResult:
        """
        Main entry point: read from BigQuery, process failed stages, update BigQuery.
        
        Returns:
            RetryResult with statistics
        """
        result = RetryResult()
        
        try:
            # 1. Read CSVRow objects from BigQuery
            self.logger.info("Reading records from BigQuery...")
            status_filters = {}
            
            # Include both "Failed" and "Skipped" statuses for retry
            if self.config.process_download:
                status_filters["document_download_status_pipeline"] = ["Failed", "Skipped"]
            if self.config.process_pdf_analysis:
                status_filters["pdf_analysis_status"] = ["Failed", "Skipped"]
            if self.config.process_enrichment:
                status_filters["llm_enrichment_status_pipeline"] = ["Failed", "Skipped"]
            
            csv_rows = bigquery_reader.read_csv_rows_from_bigquery(
                dataset_id=self.config.dataset_id,
                table_id=self.config.table_id,
                case_numbers=self.config.case_numbers,
                status_filter=status_filters if status_filters else None,
                limit=self.config.limit,
                enrichment_retry_max=self.MAX_RETRY_LIMIT,
                status_filter_use_or=True,  # Use OR logic: get records where ANY status is Failed/Skipped
            )
            
            if not csv_rows:
                self.logger.info("No records found matching retry criteria.")
                return result
            
            self.logger.info(f"Found {len(csv_rows)} records to process")
            result.records_processed = len(csv_rows)
            
            # 2. Filter records by stage and enrichment_retry limit
            # Only check the three status fields. If a stage needs data from a previous stage,
            # automatically trigger that previous stage as well.
            download_rows = []
            pdf_analysis_rows = []
            enrichment_rows = []
            
            for csv_row in csv_rows:
                # Check retry limit
                if csv_row.enrichment_retry >= self.MAX_RETRY_LIMIT:
                    self.logger.debug(
                        f"Skipping {csv_row.case_number}: retry limit reached ({csv_row.enrichment_retry})"
                    )
                    continue
                
                # Filter for document download - only check status field
                if (self.config.process_download and 
                    csv_row.document_download_status_pipeline in ["Failed", "Skipped"]):
                    download_rows.append(csv_row)
                
                # Filter for PDF analysis - only check status field
                # If download is also Failed/Skipped, it will be processed first automatically
                if (self.config.process_pdf_analysis and
                    csv_row.pdf_analysis_status in ["Failed", "Skipped"]):
                    pdf_analysis_rows.append(csv_row)
                    # If download is also Failed/Skipped, add to download_rows to process it first
                    if (self.config.process_download and
                        csv_row.document_download_status_pipeline in ["Failed", "Skipped"] and
                        csv_row not in download_rows):
                        download_rows.append(csv_row)
                
                # Filter for enrichment - only check status field
                # If PDF analysis or download are also Failed/Skipped, they will be processed first automatically
                if (self.config.process_enrichment and
                    csv_row.llm_enrichment_status_pipeline in ["Failed", "Skipped"]):
                    enrichment_rows.append(csv_row)
                    # If PDF analysis is also Failed/Skipped, add to pdf_analysis_rows
                    if (self.config.process_pdf_analysis and
                        csv_row.pdf_analysis_status in ["Failed", "Skipped"] and
                        csv_row not in pdf_analysis_rows):
                        pdf_analysis_rows.append(csv_row)
                    # If download is also Failed/Skipped, add to download_rows
                    if (self.config.process_download and
                        csv_row.document_download_status_pipeline in ["Failed", "Skipped"] and
                        csv_row not in download_rows):
                        download_rows.append(csv_row)
            
            processor_config = self._create_processor_config()
            
            # 3. Process document downloads
            download_results: Dict[str, Any] = {}
            if download_rows:
                self.logger.info(f"Processing {len(download_rows)} document downloads...")
                try:
                    # Convert CSVRow to CaseRecord
                    case_records = [data_converters.DataConverter.csv_row_to_case_record(row) for row in download_rows]
                    download_results = self.download_processor.process(case_records, processor_config)
                    
                    # Update CSVRow objects
                    for csv_row in download_rows:
                        case_number = csv_row.case_number
                        download_result = download_results.get(case_number)
                        if download_result:
                            success = (
                                (hasattr(download_result, 'success') and download_result.success) or
                                (isinstance(download_result, dict) and download_result.get('success', False))
                            )
                            status = "Success" if success else "Failed"
                            data_converters.DataConverter.update_csv_row_from_download_result(
                                csv_row, download_result, status, increment_retry=(not success)
                            )
                            self._update_retry_counter(csv_row, "document_download", success)
                            
                            if success:
                                result.download_successful += 1
                            else:
                                result.download_failed += 1
                except Exception as e:
                    self.logger.exception(f"Error processing document downloads: {e}")
                    result.errors.append(f"Document download error: {str(e)}")
            
            # 4. Process PDF analysis
            pdf_analysis_results: Dict[str, Dict[str, Any]] = {}
            if pdf_analysis_rows:
                self.logger.info(f"Processing {len(pdf_analysis_rows)} PDF analyses...")
                try:
                    # Build download_results dict for PDFs that need analysis
                    # Need to download from GCS if file_path is a GCS path, or use local path
                    pdf_download_results = {}
                    for csv_row in pdf_analysis_rows:
                        file_path = csv_row.document_file_path
                        if not file_path:
                            continue
                        
                        # If it's a GCS path, we need to download it first
                        # For now, assume the PDF processor can handle GCS paths
                        # or we need to download locally first
                        pdf_download_results[csv_row.case_number] = {
                            "success": True,
                            "file_path": file_path,
                            "gcs_path": file_path if file_path.startswith("gs://") else None,
                        }
                    
                    pdf_analysis_results = self.pdf_processor.process(pdf_download_results, processor_config)
                    
                    # Update CSVRow objects
                    for csv_row in pdf_analysis_rows:
                        case_number = csv_row.case_number
                        analysis_result = pdf_analysis_results.get(case_number)
                        if analysis_result:
                            status = "Success"
                            data_converters.DataConverter.update_csv_row_from_doc_analysis(
                                csv_row, analysis_result, status, increment_retry=False
                            )
                            self._update_retry_counter(csv_row, "pdf_analysis", True)
                            result.pdf_analysis_successful += 1
                        else:
                            # Analysis failed
                            status = "Failed"
                            csv_row.pdf_analysis_status = status
                            self._update_retry_counter(csv_row, "pdf_analysis", False)
                            result.pdf_analysis_failed += 1
                except Exception as e:
                    self.logger.exception(f"Error processing PDF analysis: {e}")
                    result.errors.append(f"PDF analysis error: {str(e)}")
            
            # 5. Process enrichment
            enrichment_batch = None
            if enrichment_rows:
                self.logger.info(f"Processing {len(enrichment_rows)} enrichments...")
                try:
                    # Convert CSVRow to CaseBatch
                    case_batch = data_converters.DataConverter.csv_row_to_case_batch(enrichment_rows)
                    
                    # Get doc_analysis_results for filtering
                    doc_analysis_for_enrichment = {}
                    for csv_row in enrichment_rows:
                        # Reconstruct doc_analysis dict from CSVRow if available
                        if csv_row.doc_analysis_is_web_claim:
                            doc_analysis_for_enrichment[csv_row.case_number] = {
                                "analysis": {
                                    "is_web_accessibility_claim": csv_row.doc_analysis_is_web_claim.lower() == "true",
                                }
                            }
                    
                    enrichment_batch = self.enrichment_processor.process(
                        case_batch, doc_analysis_for_enrichment, processor_config
                    )
                    
                    # Create enrichment map
                    enrichment_map = {
                        record.case_number: record for record in enrichment_batch.records
                    }
                    
                    # Update CSVRow objects
                    for csv_row in enrichment_rows:
                        case_number = csv_row.case_number
                        enrichment_record = enrichment_map.get(case_number)
                        if enrichment_record:
                            # Determine success based on enrichment status
                            success = enrichment_record.enrichment_status == "Complete"
                            status = "Success" if success else "Failed"
                            data_converters.DataConverter.update_csv_row_from_enrichment(
                                csv_row, enrichment_record, status, increment_retry=True
                            )
                            self._update_retry_counter(csv_row, "enrichment", success)
                            
                            if success:
                                result.enrichment_successful += 1
                            else:
                                result.enrichment_failed += 1
                        else:
                            # Enrichment failed
                            status = "Failed"
                            csv_row.llm_enrichment_status_pipeline = status
                            self._update_retry_counter(csv_row, "enrichment", False)
                            result.enrichment_failed += 1
                except Exception as e:
                    self.logger.exception(f"Error processing enrichment: {e}")
                    result.errors.append(f"Enrichment error: {str(e)}")
            
            # 6. Update BigQuery with results
            if csv_rows:
                self.logger.info(f"Updating {len(csv_rows)} records in BigQuery...")
                update_success = bigquery_reader.update_csv_rows_in_bigquery(
                    csv_rows=csv_rows,
                    dataset_id=self.config.dataset_id,
                    table_id=self.config.table_id,
                )
                if update_success:
                    result.records_updated = len(csv_rows)
                    self.logger.info(f"Successfully updated {len(csv_rows)} records in BigQuery")
                else:
                    result.errors.append("Failed to update BigQuery")
                    self.logger.error("Failed to update BigQuery")
            
        except Exception as e:
            self.logger.exception(f"Error in retry processor: {e}")
            result.errors.append(f"Retry processor error: {str(e)}")
        
        return result

