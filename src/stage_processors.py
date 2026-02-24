"""
Stage processors for pipeline stages.
Extracted from PipelineOrchestrator to enable reuse in retry processor.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

from dotenv import load_dotenv
from openai import AsyncOpenAI

from . import (
    cost_tracker,
    llm_enricher,
    pacer_scraper,
    pacer_document_downloader,
    pdf_analyzer,
)


@dataclass
class StageProcessorConfig:
    """Configuration shared across all stage processors."""
    
    output_dir: Path
    prompts_path: Optional[Path] = None
    max_enrichment_concurrency: int = 50
    max_pdf_analysis_concurrency: int = 50
    upload_downloads_to_gcs: bool = True
    gcs_bucket_name: Optional[str] = None
    cost_tracker: Optional[cost_tracker.CostTracker] = None
    logger: Optional[logging.Logger] = None
    skip_doc_analysis: bool = False


class DocumentDownloadProcessor:
    """Handles document download processing."""
    
    @staticmethod
    def _convert_pacer_url(pacer_url: str) -> Optional[str]:
        """
        Convert PACER URL from iqquerymenu.pl format to DktRpt.pl format.
        
        Example:
        https://ecf.ilnd.uscourts.gov/cgi-bin/iqquerymenu.pl?490398
        -> https://ecf.ilnd.uscourts.gov/cgi-bin/DktRpt.pl?490398
        """
        if not pacer_url:
            return None
        
        # If URL already has DktRpt.pl, return as-is
        if "DktRpt.pl" in pacer_url:
            return pacer_url
        
        # Replace iqquerymenu.pl with DktRpt.pl
        if "iqquerymenu.pl" in pacer_url:
            converted = pacer_url.replace("iqquerymenu.pl", "DktRpt.pl")
            return converted
        
        # If URL doesn't match expected patterns, return None
        return None
    
    def process(
        self,
        cases: List[pacer_scraper.CaseRecord],
        config: StageProcessorConfig,
    ) -> Dict[str, Any]:
        """
        Download PDF documents from PACER case links.
        
        Args:
            cases: List of CaseRecord objects to download documents for
            config: Stage processor configuration
            
        Returns:
            Dictionary mapping case_number to download result
        """
        logger = config.logger or logging.getLogger(self.__class__.__name__)
        
        if not cases:
            logger.info("No cases to download documents for.")
            return {}
        
        # Get PACER credentials
        load_dotenv()
        username = os.getenv("PACER_USER")
        password = os.getenv("PACER_PASS")
        
        if not username or not password:
            logger.warning("PACER credentials not found. Skipping document download.")
            return {}
        
        # Create output directory for downloads
        download_dir = config.output_dir / "downloaded_docs"
        download_dir.mkdir(parents=True, exist_ok=True)
        
        results: Dict[str, Any] = {}
        successful = 0
        failed = 0
        skipped = 0
        
        try:
            with pacer_document_downloader.PacerDocumentDownloader(
                username=username,
                password=password,
                output_dir=download_dir,
                headless=True,
                upload_to_gcs=config.upload_downloads_to_gcs,
                gcs_bucket_name=config.gcs_bucket_name,
            ) as downloader:
                for case in cases:
                    if not case.pacer_url:
                        logger.debug(f"Skipping case {case.case_number}: no PACER URL")
                        continue
                    
                    # Convert URL from iqquerymenu.pl to DktRpt.pl
                    download_url = self._convert_pacer_url(case.pacer_url)
                    if not download_url:
                        logger.warning(f"Could not convert URL for case {case.case_number}: {case.pacer_url}")
                        results[case.case_number] = {
                            "success": False,
                            "error_message": "Invalid PACER URL format"
                        }
                        failed += 1
                        continue
                    
                    logger.info(f"Downloading document for case {case.case_number}")
                    result = downloader.download_document(
                        case_url=download_url,
                        document_number=1,
                    )
                    
                    # Store result by case number
                    results[case.case_number] = result
                    
                    if result.success:
                        successful += 1
                    elif result.skipped_reason:
                        skipped += 1
                    else:
                        failed += 1
                    
                    # Small delay between downloads
                    time.sleep(1)
        
        except Exception as e:
            logger.exception(f"Error during document download: {e}")
        
        logger.info(
            f"Document download complete | records={len(cases)} successful={successful} "
            f"failed={failed} skipped={skipped}"
        )
        return results


class PDFAnalysisProcessor:
    """Handles PDF analysis processing."""
    
    def process(
        self,
        download_results: Dict[str, Any],
        config: StageProcessorConfig,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Analyze downloaded PDF documents using LLM.
        
        Args:
            download_results: Dictionary mapping case_number to download result
            config: Stage processor configuration
            
        Returns:
            Dictionary mapping case_number to PDF analysis result
        """
        logger = config.logger or logging.getLogger(self.__class__.__name__)
        
        if not download_results:
            logger.info("No downloaded documents to analyze.")
            return {}
        
        # Filter to only successful downloads and handle GCS paths
        pdf_paths = {}
        temp_download_dir = config.output_dir / "downloaded_docs" / "_temp_downloads"
        temp_download_dir.mkdir(parents=True, exist_ok=True)
        
        for case_number, result in download_results.items():
            file_path = None
            if result and hasattr(result, 'success') and result.success:
                file_path = result.file_path or result.gcs_path
            elif isinstance(result, dict) and result.get('success'):
                file_path = result.get('file_path') or result.get('gcs_path')
            
            if not file_path:
                continue
            
            # If it's a GCS path, download it first
            if file_path.startswith("gs://"):
                try:
                    from google.cloud import storage
                    # Parse GCS path: gs://bucket/path
                    gcs_path = file_path.replace("gs://", "")
                    bucket_name, blob_path = gcs_path.split("/", 1)
                    
                    client = storage.Client()
                    bucket = client.bucket(bucket_name)
                    blob = bucket.blob(blob_path)
                    
                    # Download to temp directory
                    local_filename = f"{case_number}_{Path(blob_path).name}"
                    local_path = temp_download_dir / local_filename
                    blob.download_to_filename(str(local_path))
                    pdf_paths[case_number] = local_path
                    logger.debug(f"Downloaded PDF from GCS {file_path} to {local_path}")
                except Exception as e:
                    logger.warning(f"Failed to download PDF from GCS {file_path} for case {case_number}: {e}")
                    continue
            else:
                # Local file path
                pdf_path = Path(file_path)
                if pdf_path.exists():
                    pdf_paths[case_number] = pdf_path
                else:
                    logger.warning(f"PDF file not found: {file_path} for case {case_number}")
        
        if not pdf_paths:
            logger.info("No successfully downloaded PDFs to analyze.")
            return {}
        
        # Initialize PDF analyzer
        client = AsyncOpenAI()
        analyzer = pdf_analyzer.PDFAnalyzer(
            client,
            prompts_path=config.prompts_path,
            logger=logger.getChild("PDFAnalyzer"),
        )
        
        results: Dict[str, Dict[str, Any]] = {}
        successful = 0
        failed = 0
        
        async def analyze_single_pdf(case_number: str, pdf_path: Path) -> None:
            """Analyze a single PDF and store result."""
            try:
                logger.info(f"Analyzing PDF for case {case_number}: {pdf_path}")
                analysis_result = await analyzer.analyze_pdf(pdf_path)
                results[case_number] = analysis_result
                nonlocal successful
                successful += 1
            except Exception as e:
                logger.error(f"Failed to analyze PDF for case {case_number}: {e}")
                nonlocal failed
                failed += 1
        
        # Run analysis for all PDFs with concurrency control
        semaphore = asyncio.Semaphore(config.max_pdf_analysis_concurrency)
        
        async def analyze_single_pdf_with_semaphore(case_number: str, pdf_path: Path) -> None:
            """Analyze a single PDF with semaphore control."""
            async with semaphore:
                await analyze_single_pdf(case_number, pdf_path)
        
        async def analyze_all():
            tasks = [analyze_single_pdf_with_semaphore(cn, pp) for cn, pp in pdf_paths.items()]
            await asyncio.gather(*tasks, return_exceptions=True)
        
        asyncio.run(analyze_all())
        
        logger.info(
            f"PDF analysis complete | records={len(pdf_paths)} successful={successful} failed={failed}"
        )
        return results


class EnrichmentProcessor:
    """Handles LLM enrichment processing."""
    
    @staticmethod
    def _filter_web_accessibility_cases(
        batch: pacer_scraper.CaseBatch,
        doc_analysis_results: Dict[str, Dict[str, Any]],
        logger: logging.Logger,
    ) -> pacer_scraper.CaseBatch:
        """
        Filter cases to only include those where document analysis shows web accessibility claim.
        
        Returns a new CaseBatch with only cases where is_web_accessibility_claim is True.
        """
        filtered_records = []
        
        for case in batch.records:
            analysis = doc_analysis_results.get(case.case_number)
            if not analysis:
                logger.debug(f"Skipping case {case.case_number}: no document analysis available")
                continue
            
            # Navigate to the is_web_accessibility_claim field
            analysis_section = analysis.get("analysis", {})
            is_web_claim = analysis_section.get("is_web_accessibility_claim")
            
            # Only include if explicitly True
            if is_web_claim is True:
                filtered_records.append(case)
                logger.debug(f"Including case {case.case_number}: web accessibility claim detected")
            else:
                logger.debug(
                    f"Skipping case {case.case_number}: is_web_accessibility_claim={is_web_claim}"
                )
        
        return pacer_scraper.CaseBatch(
            records=filtered_records,
            generated_at=batch.generated_at,
            source_cursor=batch.source_cursor,
        )
    
    def process(
        self,
        batch: pacer_scraper.CaseBatch,
        doc_analysis_results: Dict[str, Dict[str, Any]],
        config: StageProcessorConfig,
    ) -> llm_enricher.EnrichmentBatch:
        """
        Enrich cases with LLM-based website discovery and business intelligence.
        
        Args:
            batch: CaseBatch to enrich
            doc_analysis_results: PDF analysis results for filtering
            config: Stage processor configuration
            
        Returns:
            EnrichmentBatch with enrichment results
        """
        logger = config.logger or logging.getLogger(self.__class__.__name__)
        
        if not batch.records:
            logger.info("No cases to enrich; skipping LLM enrichment.")
            return llm_enricher.EnrichmentBatch()

        if config.skip_doc_analysis:
            filtered_cases = batch
        else:
            # Filter cases to only those with web accessibility claims
            filtered_cases = self._filter_web_accessibility_cases(batch, doc_analysis_results, logger)
        
        if not filtered_cases.records:
            logger.info("No cases with web accessibility claims; skipping LLM enrichment.")
            return llm_enricher.EnrichmentBatch()

        if config.skip_doc_analysis:
            logger.info(
                f"Enriching {len(filtered_cases.records)} cases (document analysis skipped; no web-claim filtering) "
                f"from {len(batch.records)} total cases"
            )
        else:
            logger.info(
                f"Enriching {len(filtered_cases.records)} cases with web accessibility claims "
                f"(filtered from {len(batch.records)} total cases)"
            )

        client = AsyncOpenAI()
        enricher = llm_enricher.LLMEnricher(
            client,
            prompts_path=config.prompts_path,
            max_concurrency=config.max_enrichment_concurrency,
            logger=logger.getChild("LLMEnricher"),
        )

        enrichment_batch = asyncio.run(enricher.enrich(filtered_cases))
        complete = sum(1 for record in enrichment_batch.records if record.enrichment_status == "Complete")
        
        # Record LLM cost if cost tracker is available
        if config.cost_tracker:
            enriched_cases = len(enrichment_batch.records)
            if enriched_cases > 0:
                # Estimate cost (this should match the logic in PipelineOrchestrator._record_llm_cost)
                # For now, we'll skip cost tracking in processors as it requires config values
                pass

        logger.info(
            f"Enrichment complete | records={len(enrichment_batch.records)} complete={complete} "
            f"filtered={len(batch.records) - len(filtered_cases.records)}"
        )
        return enrichment_batch

