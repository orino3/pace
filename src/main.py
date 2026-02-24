"""
Pipeline orchestrator for the lawsuit intelligence scraper.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional, Any, List

from openai import AsyncOpenAI

from . import cost_tracker, csv_generator, email_sender, llm_enricher, pacer_scraper, pacer_document_downloader, pdf_analyzer, bigquery_uploader, stage_processors


@dataclass
class PipelineConfig:
    """Runtime configuration assembled from CLI flags, env vars, and config files."""

    run_date: date
    output_dir: Path
    credential_alias: str = "default"
    lookback_days: int = 1
    dry_run: bool = False
    upload_enabled: bool = False
    cleanup_downloaded_files: bool = True
    limit: Optional[int] = None
    log_level: str = "INFO"
    prompts_path: Optional[Path] = None
    max_enrichment_concurrency: int = 50
    max_pdf_analysis_concurrency: int = 50
    llm_cost_per_call: float = 0.0
    llm_calls_per_case: float = 1.0
    email_recipients: Optional[List[str]] = None
    email_sender: Optional[str] = None
    email_subject: Optional[str] = None
    mailer_api_key: Optional[str] = None
    skip_llm_enrichment: bool = False
    skip_doc_analysis: bool = False
    upload_downloads_to_gcs: bool = True
    gcs_bucket_name: Optional[str] = None
    bigquery_dataset_id: Optional[str] = None
    bigquery_table_id: Optional[str] = None


@dataclass
class StageResult:
    """Result data for a single pipeline stage."""
    
    stage_name: str
    duration_seconds: float
    success: bool
    records_processed: int = 0
    records_successful: int = 0
    records_failed: int = 0
    records_skipped: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    error_message: Optional[str] = None


@dataclass
class PipelineResult:
    """Comprehensive output from the pipeline execution."""
    
    # Pipeline metadata
    run_date: date
    execution_start_time: datetime
    execution_end_time: Optional[datetime] = None
    total_duration_seconds: Optional[float] = None
    success: bool = True
    
    # Stage results
    pacer_scraper_result: Optional[StageResult] = None
    document_download_result: Optional[StageResult] = None
    pdf_analysis_result: Optional[StageResult] = None
    llm_enrichment_result: Optional[StageResult] = None
    csv_generation_result: Optional[StageResult] = None
    
    # Data outputs
    cases_batch: Optional[pacer_scraper.CaseBatch] = None
    enrichment_batch: Optional[llm_enricher.EnrichmentBatch] = None
    download_results: Dict[str, Any] = field(default_factory=dict)
    doc_analysis_results: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    csv_rows: List[csv_generator.CSVRow] = field(default_factory=list)
    
    # File paths
    csv_path: Optional[Path] = None
    cost_report_path: Optional[Path] = None
    pacer_summary_path: Optional[Path] = None
    
    # Cost tracking
    cost_report: Optional[cost_tracker.DailyCostReport] = None
    
    # Stage statistics (for backward compatibility)
    stage_stats: List[Dict[str, object]] = field(default_factory=list)
    
    def get_total_cases(self) -> int:
        """Get total number of cases processed."""
        if self.cases_batch:
            return len(self.cases_batch.records)
        return 0
    
    def get_enriched_cases(self) -> int:
        """Get number of cases that were enriched."""
        if self.enrichment_batch:
            return len(self.enrichment_batch.records)
        return 0
    
    def get_successful_downloads(self) -> int:
        """Get number of successful document downloads."""
        if self.document_download_result:
            return self.document_download_result.records_successful
        return 0
    
    def get_analyzed_documents(self) -> int:
        """Get number of successfully analyzed documents."""
        if self.pdf_analysis_result:
            return self.pdf_analysis_result.records_successful
        return 0
    
    def get_web_accessibility_claims(self) -> int:
        """Get number of cases identified as web accessibility claims."""
        if not self.doc_analysis_results:
            return 0
        count = 0
        for analysis in self.doc_analysis_results.values():
            if isinstance(analysis, dict):
                analysis_section = analysis.get("analysis", {})
                if analysis_section.get("is_web_accessibility_claim") is True:
                    count += 1
        return count


class PipelineOrchestrator:
    """Coordinates the four stage pipeline and cost tracking."""

    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(self.__class__.__name__)
        self.cost_tracker = cost_tracker.CostTracker(run_date=config.run_date)
        self._stage_stats: list[Dict[str, object]] = []

        self.output_root = self.config.output_dir
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.paths = {
            "intermediate": self.output_root / "intermediate",
            "csv": self.output_root / "lawsuits",
            "reports": self.output_root / "reports",
        }
        for path in self.paths.values():
            path.mkdir(parents=True, exist_ok=True)
        
        # Initialize stage processors
        self.download_processor = stage_processors.DocumentDownloadProcessor()
        self.pdf_processor = stage_processors.PDFAnalysisProcessor()
        self.enrichment_processor = stage_processors.EnrichmentProcessor()
    
    def _create_processor_config(self) -> stage_processors.StageProcessorConfig:
        """Create shared processor configuration."""
        return stage_processors.StageProcessorConfig(
            output_dir=self.output_root,
            prompts_path=self.config.prompts_path,
            max_enrichment_concurrency=self.config.max_enrichment_concurrency,
            max_pdf_analysis_concurrency=self.config.max_pdf_analysis_concurrency,
            upload_downloads_to_gcs=self.config.upload_downloads_to_gcs,
            gcs_bucket_name=self.config.gcs_bucket_name,
            cost_tracker=self.cost_tracker,
            logger=self.logger,
            skip_doc_analysis=self.config.skip_doc_analysis,
        )

    def run(self) -> PipelineResult:
        """
        Execute the full workflow in sequence and return comprehensive results.
        """
        execution_start = datetime.now(timezone.utc)
        self.logger.info("Starting pipeline | run_date=%s dry_run=%s", self.config.run_date, self.config.dry_run)

        # Initialize result object
        result = PipelineResult(
            run_date=self.config.run_date,
            execution_start_time=execution_start,
        )

        cases_batch: pacer_scraper.CaseBatch = pacer_scraper.CaseBatch()
        enrichment_batch: llm_enricher.EnrichmentBatch = llm_enricher.EnrichmentBatch()
        csv_path: Optional[Path] = None
        cost_report_path: Optional[Path] = None
        pacer_summary_path: Optional[Path] = None

        download_results: Dict[str, Any] = {}
        doc_analysis_results: Dict[str, Dict[str, Any]] = {}
        
        # PACER Scraper Stage
        try:
            cases_batch, pacer_summary_path = self._run_pacer_scraper()
            result.cases_batch = cases_batch
            result.pacer_summary_path = pacer_summary_path
            result.pacer_scraper_result = self._extract_stage_result("pacer_scraper")
        except Exception as e:
            self.logger.exception("PACER scraper failed. Continuing with empty batch.")
            cases_batch = pacer_scraper.CaseBatch()
            result.cases_batch = cases_batch
            result.pacer_scraper_result = StageResult(
                stage_name="pacer_scraper",
                duration_seconds=0.0,
                success=False,
                error_message=str(e),
            )

        # Document Download Stage
        if self.config.skip_doc_analysis:
            self.logger.info("Skipping document download and PDF analysis (--skip-doc-analysis).")
            result.document_download_result = StageResult(
                stage_name="document_download",
                duration_seconds=0.0,
                success=True,
                records_skipped=len(cases_batch.records),
                metadata={"skipped": True, "reason": "skip_doc_analysis flag set"},
            )
        else:
            try:
                download_results = self._run_document_download(cases_batch)
                result.download_results = download_results
                result.document_download_result = self._extract_stage_result("document_download")
            except Exception as e:
                self.logger.exception("Document download stage failed. Continuing without downloads.")
                result.document_download_result = StageResult(
                    stage_name="document_download",
                    duration_seconds=0.0,
                    success=False,
                    error_message=str(e),
                )

            # PDF Analysis Stage
            try:
                doc_analysis_results = self._run_pdf_analysis(download_results)
                result.doc_analysis_results = doc_analysis_results
                result.pdf_analysis_result = self._extract_stage_result("pdf_analysis")
            except Exception as e:
                self.logger.exception("PDF analysis stage failed. Continuing without analysis.")
                result.pdf_analysis_result = StageResult(
                    stage_name="pdf_analysis",
                    duration_seconds=0.0,
                    success=False,
                    error_message=str(e),
                )

        # LLM Enrichment Stage
        if self.config.skip_llm_enrichment:
            self.logger.info("Skipping LLM enrichment (--skip-llm-enrichment).")
            result.llm_enrichment_result = StageResult(
                stage_name="llm_enrichment",
                duration_seconds=0.0,
                success=True,
                records_skipped=len(cases_batch.records),
                metadata={"skipped": True, "reason": "skip_llm_enrichment flag set"},
            )
        else:
            try:
                # Only enrich cases where document analysis shows web accessibility claim
                enrichment_batch = self._run_enrichment(cases_batch, doc_analysis_results)
                result.enrichment_batch = enrichment_batch
                result.llm_enrichment_result = self._extract_stage_result("llm_enrichment")
            except Exception as e:
                self.logger.exception("Enrichment stage failed. Continuing without enrichment data.")
                enrichment_batch = llm_enricher.EnrichmentBatch()
                result.enrichment_batch = enrichment_batch
                result.llm_enrichment_result = StageResult(
                    stage_name="llm_enrichment",
                    duration_seconds=0.0,
                    success=False,
                    error_message=str(e),
                )

        # CSV Generation Stage
        csv_rows: List[csv_generator.CSVRow] = []
        try:
            # Prepare CSVRow objects first (need result object for status)
            csv_rows = self._prepare_csv_rows(
                cases_batch, enrichment_batch, download_results, doc_analysis_results, result
            )
            
            # Generate CSV from rows
            generator = csv_generator.CSVGenerator(output_dir=self.paths["csv"])
            processing_date = csv_generator.CSVGenerator._derive_processing_date(cases_batch)
            csv_path = generator.render(csv_rows, processing_date=processing_date)
            
            result.csv_path = csv_path
            result.csv_rows = csv_rows
            
            start = time.perf_counter()
            self._emit_stage_stats(
                "csv_generation",
                start,
                {"records": len(csv_rows), "csv_path": str(csv_path)},
            )
            result.csv_generation_result = self._extract_stage_result("csv_generation")
        except Exception as e:
            self.logger.exception("CSV generation failed.")
            result.csv_generation_result = StageResult(
                stage_name="csv_generation",
                duration_seconds=0.0,
                success=False,
                error_message=str(e),
            )
        
        # Clean up downloaded files after processing (if enabled)
        if self.config.cleanup_downloaded_files:
            try:
                self._cleanup_downloaded_files(download_results)
            except Exception as e:
                self.logger.exception("Failed to cleanup downloaded files.")
        
        # Finalization (cost report, etc.)
        try:
            cost_report_path, cost_report = self._finalize(cases_batch, enrichment_batch, csv_path)
            result.cost_report_path = cost_report_path
            result.cost_report = cost_report
        except Exception as e:
            self.logger.exception("Finalization failed.")
        
        # Calculate total execution time
        execution_end = datetime.now(timezone.utc)
        result.execution_end_time = execution_end
        result.total_duration_seconds = (execution_end - execution_start).total_seconds()
        
        # Copy stage stats for backward compatibility
        result.stage_stats = self._stage_stats.copy()
        
        # Determine overall success (all critical stages succeeded)
        result.success = (
            result.pacer_scraper_result is None or result.pacer_scraper_result.success
        ) and (
            result.csv_generation_result is None or result.csv_generation_result.success
        )

        return result

    # ------------------------------------------------------------------ #
    # Individual stages
    # ------------------------------------------------------------------ #
    def _run_pacer_scraper(self) -> tuple[pacer_scraper.CaseBatch, Path]:
        start = time.perf_counter()
        since = self._calculate_pacer_since()
        scraper = pacer_scraper.PACERScraper(
            credential_alias=self.config.credential_alias,
            output_root=self.output_root,
            cost_tracker=self.cost_tracker,
            logger=self.logger.getChild("PACER"),
        )
        batch = scraper.fetch_new_cases(since=since, limit=self.config.limit)
        summary_path = batch.save_summary(self.paths["intermediate"])
        self._emit_stage_stats(
            "pacer_scraper",
            start,
            {"records": len(batch.records), "summary_path": str(summary_path)},
        )
        return batch, summary_path

    def _run_enrichment(
        self,
        batch: pacer_scraper.CaseBatch,
        doc_analysis_results: Dict[str, Dict[str, Any]],
    ) -> llm_enricher.EnrichmentBatch:
        start = time.perf_counter()
        if not batch.records:
            self.logger.info("No cases to enrich; skipping LLM enrichment.")
            enrichment_batch = llm_enricher.EnrichmentBatch()
            self._emit_stage_stats("llm_enrichment", start, {"records": 0, "filtered": 0})
            return enrichment_batch

        processor_config = self._create_processor_config()
        enrichment_batch = self.enrichment_processor.process(batch, doc_analysis_results, processor_config)
        
        complete = sum(1 for record in enrichment_batch.records if record.enrichment_status == "Complete")
        self._record_llm_cost(len(enrichment_batch.records))
        
        # Calculate filtered count
        if self.config.skip_doc_analysis:
            filtered = 0
        else:
            filtered = len(batch.records) - len(enrichment_batch.records)

        self._emit_stage_stats(
            "llm_enrichment",
            start,
            {
                "records": len(enrichment_batch.records),
                "complete": complete,
                "filtered": filtered,
                "web_claims": len(enrichment_batch.records),
            },
        )
        return enrichment_batch
    

    
    def _prepare_csv_rows(
        self,
        batch: pacer_scraper.CaseBatch,
        enrichment: llm_enricher.EnrichmentBatch,
        download_results: Dict[str, Any],
        doc_analysis_results: Dict[str, Dict[str, Any]],
        result: PipelineResult,
    ) -> List[csv_generator.CSVRow]:
        """Prepare CSVRow objects from all pipeline data."""
        enrichment_map: Dict[str, llm_enricher.EnrichmentRecord] = {
            record.case_number: record for record in enrichment.records
        }
        
        processing_date = csv_generator.CSVGenerator._derive_processing_date(batch)
        csv_rows: List[csv_generator.CSVRow] = []
        
        # Determine pipeline stage statuses
        pacer_status = "Success" if result.pacer_scraper_result and result.pacer_scraper_result.success else "Failed"
        download_status = "Skipped"
        if not self.config.skip_doc_analysis:
            if result.document_download_result:
                download_status = "Success" if result.document_download_result.success else "Failed"
        
        pdf_status = "Skipped"
        if not self.config.skip_doc_analysis and result.pdf_analysis_result:
            pdf_status = "Success" if result.pdf_analysis_result.success else "Failed"
        
        enrichment_status = "Skipped"
        if not self.config.skip_llm_enrichment and result.llm_enrichment_result:
            enrichment_status = "Success" if result.llm_enrichment_result.success else "Failed"
        
        csv_status = "Success"  # Will be updated after CSV generation
        
        # Create CSVRow for each case
        for case in batch.records:
            enrichment_record = enrichment_map.get(case.case_number)
            download_result = download_results.get(case.case_number)
            doc_analysis = doc_analysis_results.get(case.case_number)
            
            csv_row = csv_generator.CSVGenerator.create_csv_row(
                case=case,
                enrichment=enrichment_record,
                processing_date=processing_date,
                download_result=download_result,
                doc_analysis=doc_analysis,
                skip_llm_enrichment=self.config.skip_llm_enrichment,
                pacer_scraper_status=pacer_status,
                document_download_status_pipeline=download_status,
                pdf_analysis_status=pdf_status,
                llm_enrichment_status_pipeline=enrichment_status,
                csv_generation_status=csv_status,
            )
            csv_rows.append(csv_row)
        
        # Include enrichment records that reference case numbers not found in PACER results
        for case_number, enrichment_record in enrichment_map.items():
            if any(row.case_number == case_number for row in csv_rows):
                continue
            csv_row = csv_generator.CSVGenerator.create_csv_row(
                case=None,
                enrichment=enrichment_record,
                processing_date=processing_date,
                download_result=None,
                doc_analysis=None,
                skip_llm_enrichment=self.config.skip_llm_enrichment,
                pacer_scraper_status=pacer_status,
                document_download_status_pipeline=download_status,
                pdf_analysis_status=pdf_status,
                llm_enrichment_status_pipeline=enrichment_status,
                csv_generation_status=csv_status,
            )
            csv_rows.append(csv_row)
        
        return csv_rows
    
    def _run_document_download(
        self,
        batch: pacer_scraper.CaseBatch,
    ) -> Dict[str, Any]:
        """Download PDF documents from PACER case links."""
        start = time.perf_counter()
        if not batch.records:
            self.logger.info("No cases to download documents for.")
            self._emit_stage_stats("document_download", start, {"records": 0, "successful": 0})
            return {}
        
        processor_config = self._create_processor_config()
        results = self.download_processor.process(batch.records, processor_config)
        
        # Calculate stats for logging
        successful = sum(1 for r in results.values() if (hasattr(r, 'success') and r.success) or (isinstance(r, dict) and r.get('success')))
        failed = sum(1 for r in results.values() if (hasattr(r, 'success') and not r.success and not getattr(r, 'skipped_reason', None)) or (isinstance(r, dict) and not r.get('success') and not r.get('skipped_reason')))
        skipped = sum(1 for r in results.values() if getattr(r, 'skipped_reason', None) or (isinstance(r, dict) and r.get('skipped_reason')))
        
        self._emit_stage_stats(
            "document_download",
            start,
            {
                "records": len(batch.records),
                "successful": successful,
                "failed": failed,
                "skipped": skipped,
            },
        )
        return results
    
    def _run_pdf_analysis(
        self,
        download_results: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        """Analyze downloaded PDF documents using LLM."""
        start = time.perf_counter()
        if not download_results:
            self.logger.info("No downloaded documents to analyze.")
            self._emit_stage_stats("pdf_analysis", start, {"records": 0, "successful": 0})
            return {}
        
        processor_config = self._create_processor_config()
        results = self.pdf_processor.process(download_results, processor_config)
        
        # Calculate stats for logging
        successful = len(results)
        failed = sum(1 for r in download_results.values() if (hasattr(r, 'success') and r.success) or (isinstance(r, dict) and r.get('success'))) - successful
        
        self._emit_stage_stats(
            "pdf_analysis",
            start,
            {
                "records": len(download_results),
                "successful": successful,
                "failed": max(0, failed),
            },
        )
        return results
    
    def _cleanup_downloaded_files(self, download_results: Dict[str, Any]) -> None:
        """Clean up downloaded PDF files after processing is complete."""
        if not download_results:
            self.logger.debug("No download results to cleanup.")
            return
        
        download_dir = self.output_root / "downloaded_docs"
        if not download_dir.exists():
            self.logger.debug(f"Download directory does not exist: {download_dir}")
            return
        
        deleted_count = 0
        failed_count = 0
        
        for case_number, result in download_results.items():
            file_path = None
            
            # Extract file path from result
            if result and hasattr(result, 'file_path') and result.file_path:
                file_path = Path(result.file_path)
            elif isinstance(result, dict) and result.get('file_path'):
                file_path = Path(result['file_path'])
            
            if not file_path or not file_path.exists():
                continue
            
            try:
                file_path.unlink()
                deleted_count += 1
                self.logger.debug(f"Deleted downloaded file: {file_path}")
            except Exception as e:
                failed_count += 1
                self.logger.warning(f"Failed to delete file {file_path}: {e}")
        
        # Also try to remove the download directory if it's empty
        try:
            if download_dir.exists() and not any(download_dir.iterdir()):
                download_dir.rmdir()
                self.logger.debug(f"Removed empty download directory: {download_dir}")
        except Exception as e:
            self.logger.debug(f"Could not remove download directory (may not be empty): {e}")
        
        if deleted_count > 0:
            self.logger.info(f"Cleaned up {deleted_count} downloaded file(s). {failed_count} failed.")
    

    # ------------------------------------------------------------------ #
    # Finalization
    # ------------------------------------------------------------------ #
    def _finalize(
        self,
        cases: pacer_scraper.CaseBatch,
        enrichment: llm_enricher.EnrichmentBatch,
        csv_path: Optional[Path],
    ) -> tuple[Path, cost_tracker.DailyCostReport]:
        """
        Persist the cost report, log stats, and trigger uploads if required.
        Returns the report path and report object.
        """
        success_rate = self._compute_enrichment_success_rate(enrichment)
        failure_reasons = self._tally_failure_reasons(enrichment)
        report = self.cost_tracker.build_report(len(cases.records), success_rate, failure_reasons)
        report_path = self.cost_tracker.save_report(self.paths["reports"], report)

        summary = {
            "csv_path": str(csv_path) if csv_path else "",
            "cost_report": str(report_path),
            "stages": self._stage_stats,
        }
        self.logger.info("Pipeline finalized | summary=%s", summary)

        if self.config.upload_enabled:
            self.logger.info("Upload flag enabled, but no upload handler is implemented yet.")
        
        return report_path, report

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _calculate_pacer_since(self) -> datetime:
        anchor = datetime.combine(self.config.run_date, datetime.min.time()).replace(tzinfo=timezone.utc)
        delta = timedelta(days=max(0, self.config.lookback_days))
        return anchor - delta

    def _emit_stage_stats(self, stage: str, started_at: float, metrics: Dict[str, object]) -> None:
        duration = time.perf_counter() - started_at
        payload = {"stage": stage, "duration_seconds": round(duration, 2)} | metrics
        self._stage_stats.append(payload)
        formatted = ", ".join(f"{key}={value}" for key, value in payload.items() if key != "stage")
        self.logger.info("%s complete | %s", stage, formatted)
    
    def _extract_stage_result(self, stage_name: str) -> Optional[StageResult]:
        """
        Extract stage result from the most recent stage stats entry matching the stage name.
        """
        # Find the most recent entry for this stage
        for stat in reversed(self._stage_stats):
            if stat.get("stage") == stage_name:
                duration = stat.get("duration_seconds", 0.0)
                records = stat.get("records", 0)
                successful = stat.get("successful", stat.get("complete", 0))
                failed = stat.get("failed", 0)
                skipped = stat.get("skipped", 0)
                
                # Determine success based on stage-specific logic
                success = True
                if stage_name == "pacer_scraper":
                    success = records >= 0  # Always successful if no exception
                elif stage_name == "document_download":
                    success = failed == 0 or (successful + skipped) > 0
                elif stage_name == "pdf_analysis":
                    success = failed == 0 or successful > 0
                elif stage_name == "llm_enrichment":
                    success = failed == 0 or successful > 0
                elif stage_name == "csv_generation":
                    # CSV generation is successful if csv_path is present in metadata
                    success = stat.get("csv_path") is not None or stat.get("records", 0) >= 0
                
                # Extract metadata (all non-standard fields)
                metadata = {k: v for k, v in stat.items() 
                           if k not in ("stage", "duration_seconds", "records", "successful", 
                                       "complete", "failed", "skipped", "filtered", "web_claims")}
                
                return StageResult(
                    stage_name=stage_name,
                    duration_seconds=float(duration),
                    success=success,
                    records_processed=int(records),
                    records_successful=int(successful),
                    records_failed=int(failed),
                    records_skipped=int(skipped),
                    metadata=metadata,
                )
        return None

    def _compute_enrichment_success_rate(self, enrichment: llm_enricher.EnrichmentBatch) -> float:
        total = len(enrichment.records)
        if not total:
            return 0.0
        successes = sum(1 for record in enrichment.records if record.enrichment_status == "Complete")
        return round(successes / total, 4)

    def _tally_failure_reasons(self, enrichment: llm_enricher.EnrichmentBatch) -> Dict[str, int]:
        breakdown: Dict[str, int] = {}
        for record in enrichment.records:
            if record.enrichment_status == "Complete":
                continue
            reason = record.enrichment_failure_reason or record.enrichment_status or "unknown"
            breakdown[reason] = breakdown.get(reason, 0) + 1
        return breakdown

    def _record_llm_cost(self, enriched_cases: int) -> None:
        if enriched_cases <= 0 or self.config.llm_cost_per_call <= 0:
            return
        total_calls = enriched_cases * max(1.0, self.config.llm_calls_per_case)
        total_cost = total_calls * self.config.llm_cost_per_call
        event = cost_tracker.CostEvent(
            service="llm_api",
            action="enrichment_prompt",
            units=float(total_calls),
            cost_usd=float(total_cost),
            metadata={"cases": str(enriched_cases)},
        )
        try:
            self.cost_tracker.record(event)
        except Exception:
            self.logger.warning("Failed to record LLM cost event.", exc_info=True)

def _parse_args() -> argparse.Namespace:
    # Local helpers so we don't pollute module scope
    def env_str(name: str, default: Optional[str]) -> Optional[str]:
        val = os.getenv(name)
        return val if val not in (None, "") else default

    def env_int(name: str, default: Optional[int]) -> Optional[int]:
        val = os.getenv(name)
        if val in (None, ""):
            return default
        return int(val)

    def env_float(name: str, default: float) -> float:
        val = os.getenv(name)
        if val in (None, ""):
            return default
        return float(val)

    def env_bool(name: str, default: bool = False) -> bool:
        val = os.getenv(name)
        if val is None:
            return default
        return val.strip().lower() in ("1", "true", "yes", "y", "on")

    parser = argparse.ArgumentParser(
        description="Run the lawsuit intelligence scraper pipeline."
    )

    # ------------ core runtime options ------------

    parser.add_argument(
        "--run-date",
        default=env_str("RUN_DATE", date.today().isoformat()),
        help="Logical run date (YYYY-MM-DD). Env: RUN_DATE",
    )

    parser.add_argument(
        "--output-dir",
        default=env_str(
            "OUTPUT_DIR",
            str(Path(__file__).resolve().parents[1] / "output"),
        ),
        help="Root directory for all pipeline artifacts. Env: OUTPUT_DIR",
    )

    parser.add_argument(
        "--credential-alias",
        default=env_str("CREDENTIAL_ALIAS", "default"),
        help="PACER credential alias from config. Env: CREDENTIAL_ALIAS",
    )

    parser.add_argument(
        "--lookback-days",
        type=int,
        default=env_int("LOOKBACK_DAYS", 1),
        help="How many days to look back when querying PACER. Env: LOOKBACK_DAYS",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=env_int("LIMIT", None),
        help="Maximum number of cases to fetch. Env: LIMIT",
    )

    parser.add_argument(
        "--prompts-path",
        default=env_str("PROMPTS_PATH", None),
        help="Optional override for config/prompts.yaml. Env: PROMPTS_PATH",
    )

    parser.add_argument(
        "--max-concurrency",
        type=int,
        default=env_int("MAX_CONCURRENCY", 25),
        help="Max concurrent LLM enrichment calls. Env: MAX_CONCURRENCY",
    )

    parser.add_argument(
        "--max-pdf-analysis-concurrency",
        type=int,
        default=env_int("MAX_PDF_ANALYSIS_CONCURRENCY", 25),
        help="Max concurrent PDF analysis calls. Env: MAX_PDF_ANALYSIS_CONCURRENCY",
    )

    parser.add_argument(
        "--log-level",
        default=env_str("LOG_LEVEL", "INFO"),
        help="Logging level (DEBUG, INFO, WARNING, ERROR). Env: LOG_LEVEL",
    )

    # ------------ boolean flags ------------

    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=env_bool("DRY_RUN", False),
        help="Skip uploads and optional integrations. Env: DRY_RUN=true/false",
    )

    parser.add_argument(
        "--upload",
        action="store_true",
        default=env_bool("UPLOAD", False),
        help="Enable uploads to cloud targets (placeholder). Env: UPLOAD=true/false",
    )

    parser.add_argument(
        "--keep-downloaded-files",
        action="store_true",
        default=env_bool("KEEP_DOWNLOADED_FILES", False),
        help=(
            "Keep downloaded PDF files after processing (disable cleanup). "
            "Env: KEEP_DOWNLOADED_FILES=true/false"
        ),
    )

    parser.add_argument(
        "--skip-llm-enrichment",
        action="store_true",
        default=env_bool("SKIP_LLM_ENRICHMENT", False),
        help="Skip web search enrichment using LLM. Env: SKIP_LLM_ENRICHMENT=true/false",
    )

    parser.add_argument(
        "--skip-doc-analysis",
        action="store_true",
        default=env_bool("SKIP_DOC_ANALYSIS", False),
        help="Skip document downloading and PDF analysis. Env: SKIP_DOC_ANALYSIS=true/false",
    )

    parser.add_argument(
        "--upload-downloads-to-gcs",
        action="store_true",
        default=env_bool("UPLOAD_DOWNLOADS_TO_GCS", True),
        help="Upload downloaded PDFs to GCS bucket. Env: UPLOAD_DOWNLOADS_TO_GCS=true/false",
    )

    parser.add_argument(
        "--gcs-bucket-name",
        type=str,
        default=env_str("GCS_BUCKET", None),
        help="GCS bucket name for uploading downloaded PDFs. Env: GCS_BUCKET",
    )

    parser.add_argument(
        "--bigquery-dataset-id",
        type=str,
        default=env_str("BIGQUERY_DATASET_ID", None),
        help="BigQuery dataset ID (project ID is auto-detected from service account). Env: BIGQUERY_DATASET_ID",
    )

    parser.add_argument(
        "--bigquery-table-id",
        type=str,
        default=env_str("BIGQUERY_TABLE_ID", None),
        help="BigQuery table ID. Env: BIGQUERY_TABLE_ID",
    )

    # ------------ cost tracking ------------

    parser.add_argument(
        "--llm-cost-per-call",
        type=float,
        default=env_float("LLM_COST_PER_CALL", 0.0),
        help="Estimated USD cost per LLM call. Env: LLM_COST_PER_CALL",
    )

    parser.add_argument(
        "--llm-calls-per-case",
        type=float,
        default=env_float("LLM_CALLS_PER_CASE", 1.0),
        help="Number of LLM calls per case. Env: LLM_CALLS_PER_CASE",
    )

    # ------------ email / notifications ------------

    parser.add_argument(
        "--email-recipients",
        type=str,
        default=env_str("PIPELINE_EMAIL_RECIPIENTS", None),
        help=(
            "Comma-separated email addresses to receive the generated CSV. "
            "Env: PIPELINE_EMAIL_RECIPIENTS"
        ),
    )
    parser.add_argument(
        "--email-sender",
        type=str,
        default=env_str("PIPELINE_EMAIL_SENDER", None),
        help="Sender email to use for the CSV email. Env: PIPELINE_EMAIL_SENDER",
    )
    parser.add_argument(
        "--email-subject",
        type=str,
        default=env_str("PIPELINE_EMAIL_SUBJECT", None),      
        help=(
            "Subject line for the CSV email. Defaults to 'Lawsuit CSV: {filename}' "
            "if not specified. Env: PIPELINE_EMAIL_SUBJECT"
        ),
    )
    parser.add_argument(
        "--mailer-api-key",
        type=str,
        default=env_str("SENDGRID_API_KEY", None),
        help="MailerSend API key. Env: SENDGRID_API_KEY",
    )

    return parser.parse_args()


def _build_config(args: argparse.Namespace) -> PipelineConfig:
    try:
        run_date = date.fromisoformat(args.run_date)
    except ValueError as exc:  # pragma: no cover - defensive parsing
        raise SystemExit(f"Invalid --run-date value '{args.run_date}': {exc}") from exc

    output_dir = Path(args.output_dir).expanduser().resolve()
    prompts_path = Path(args.prompts_path).expanduser().resolve() if args.prompts_path else None

    return PipelineConfig(
        run_date=run_date,
        output_dir=output_dir,
        credential_alias=args.credential_alias,
        lookback_days=max(0, int(args.lookback_days)),
        dry_run=bool(args.dry_run),
        upload_enabled=bool(args.upload),
        cleanup_downloaded_files=not bool(args.keep_downloaded_files),
        limit=args.limit,
        log_level=args.log_level.upper(),
        prompts_path=prompts_path,
        max_enrichment_concurrency=max(1, int(args.max_concurrency)),
        max_pdf_analysis_concurrency=max(1, int(args.max_pdf_analysis_concurrency)),
        llm_cost_per_call=max(0.0, float(args.llm_cost_per_call)),
        llm_calls_per_case=max(0.0, float(args.llm_calls_per_case)),
        email_recipients=_parse_email_recipients(
            args.email_recipients or os.environ.get("PIPELINE_EMAIL_RECIPIENTS")
        ),
        email_sender=args.email_sender or os.environ.get("PIPELINE_EMAIL_SENDER"),
        email_subject=args.email_subject or os.environ.get("PIPELINE_EMAIL_SUBJECT"),
        mailer_api_key=args.mailer_api_key or os.environ.get("SENDGRID_API_KEY"),
        skip_llm_enrichment=bool(args.skip_llm_enrichment),
        skip_doc_analysis=bool(args.skip_doc_analysis),
        upload_downloads_to_gcs=bool(args.upload_downloads_to_gcs),
        gcs_bucket_name=args.gcs_bucket_name,
        bigquery_dataset_id=args.bigquery_dataset_id,
        bigquery_table_id=args.bigquery_table_id,
    )


def _parse_email_recipients(recipients_str: Optional[str]) -> Optional[List[str]]:
    """
    Parse comma-separated email addresses into a list.
    
    Args:
        recipients_str: Comma-separated string of email addresses, or None.
    
    Returns:
        List of email addresses (stripped of whitespace), or None if input is None/empty.
    """
    if not recipients_str:
        return None
    
    # Split by comma and strip whitespace from each email
    recipients = [email.strip() for email in recipients_str.split(",") if email.strip()]
    return recipients if recipients else None


def _configure_logging(level: str) -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        force=True,
    )


def _send_output_via_email(csv_path: Optional[Path], config: PipelineConfig) -> bool:
    """
    Send CSV via email.
    
    Returns:
        True if email was sent successfully, False otherwise
    """
    logger = logging.getLogger(__name__).getChild("Email")
    if not csv_path:
        logger.info("Skipping email: CSV path missing.")
        return False
    if not config.email_recipients:
        logger.info("Skipping email: recipients not configured.")
        return False
    if not config.mailer_api_key:
        logger.info("Skipping email: MailerSend API key not configured.")
        return False

    sender = config.email_sender or "noreply@example.com"
    subject = config.email_subject or f"Lawsuit CSV: {csv_path.name}"
    logger.info("Sending CSV %s to %s", csv_path, ", ".join(config.email_recipients))
    success = email_sender.send_csv_email(
        csv_path, config.email_recipients, sender, config.mailer_api_key, subject=subject
    )

    if not success:
        logger.error("Failed to email CSV to %s", ", ".join(config.email_recipients))
    
    return success


def main() -> None:
    """
    Entry point for CLI usage.
    """
    args = _parse_args()
    config = _build_config(args)
    _configure_logging(config.log_level)

    orchestrator = PipelineOrchestrator(config)
    try:
        result = orchestrator.run()
        logger = logging.getLogger(__name__)
        
        # Log comprehensive summary
        logger.info(
            "Pipeline run completed | success=%s duration=%.2fs cases=%d enriched=%d "
            "downloads=%d analyzed=%d web_claims=%d csv_path=%s",
            result.success,
            result.total_duration_seconds or 0.0,
            result.get_total_cases(),
            result.get_enriched_cases(),
            result.get_successful_downloads(),
            result.get_analyzed_documents(),
            result.get_web_accessibility_claims(),
            result.csv_path,
        )
        
        # Send email with CSV if configured
        email_sent = _send_output_via_email(result.csv_path, config)
        
        # Upload to BigQuery only if email was sent successfully
        if email_sent and result.csv_rows and config.bigquery_dataset_id and config.bigquery_table_id:
            logger.info("Uploading CSV rows to BigQuery...")
            bigquery_success = bigquery_uploader.upload_to_bigquery(
                csv_rows=result.csv_rows,
                dataset_id=config.bigquery_dataset_id,
                table_id=config.bigquery_table_id,
            )
            if bigquery_success:
                logger.info("Successfully uploaded to BigQuery")
            else:
                logger.warning("Failed to upload to BigQuery")
        elif email_sent and result.csv_rows:
            logger.info("Skipping BigQuery upload: configuration not provided")
        elif not email_sent:
            logger.info("Skipping BigQuery upload: email was not sent")
    except KeyboardInterrupt:  # pragma: no cover - manual interruption
        logging.getLogger(__name__).warning("Pipeline interrupted by user.")
        sys.exit(130)
    except Exception as exc:
        logging.getLogger(__name__).exception("Pipeline run failed: %s", exc)
        raise


if __name__ == "__main__":
    main()
