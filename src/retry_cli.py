"""
CLI entry point for retry processor.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Optional

from . import retry_processor


def _parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    
    def env_str(name: str, default: Optional[str]) -> Optional[str]:
        val = os.getenv(name)
        return val if val not in (None, "") else default

    def env_int(name: str, default: Optional[int]) -> Optional[int]:
        val = os.getenv(name)
        if val in (None, ""):
            return default
        return int(val)

    def env_bool(name: str, default: bool = False) -> bool:
        val = os.getenv(name)
        if val is None:
            return default
        return val.strip().lower() in ("1", "true", "yes", "y", "on")

    parser = argparse.ArgumentParser(
        description="Retry/reprocess failed pipeline stages for records in BigQuery."
    )

    parser.add_argument(
        "--dataset-id",
        type=str,
        default=env_str("BIGQUERY_DATASET_ID", None),
        help="BigQuery dataset ID. Env: BIGQUERY_DATASET_ID",
    )

    parser.add_argument(
        "--table-id",
        type=str,
        default=env_str("BIGQUERY_TABLE_ID", None),
        help="BigQuery table ID. Env: BIGQUERY_TABLE_ID",
    )

    parser.add_argument(
        "--output-dir",
        default=env_str(
            "OUTPUT_DIR",
            str(Path(__file__).resolve().parents[1] / "output"),
        ),
        help="Root directory for processing artifacts. Env: OUTPUT_DIR",
    )

    parser.add_argument(
        "--prompts-path",
        default=env_str("PROMPTS_PATH", None),
        help="Optional override for config/prompts.yaml. Env: PROMPTS_PATH",
    )

    parser.add_argument(
        "--max-enrichment-concurrency",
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
        "--gcs-bucket-name",
        type=str,
        default=env_str("GCS_BUCKET", None),
        help="GCS bucket name for uploading downloaded PDFs. Env: GCS_BUCKET",
    )

    parser.add_argument(
        "--log-level",
        default=env_str("LOG_LEVEL", "INFO"),
        help="Logging level (DEBUG, INFO, WARNING, ERROR). Env: LOG_LEVEL",
    )

    parser.add_argument(
        "--process-download",
        action="store_true",
        default=env_bool("RETRY_PROCESS_DOWNLOAD", False),
        help="Process document downloads. Env: RETRY_PROCESS_DOWNLOAD=true/false",
    )

    parser.add_argument(
        "--process-pdf-analysis",
        action="store_true",
        default=env_bool("RETRY_PROCESS_PDF_ANALYSIS", False),
        help="Process PDF analysis. Env: RETRY_PROCESS_PDF_ANALYSIS=true/false",
    )

    parser.add_argument(
        "--process-enrichment",
        action="store_true",
        default=env_bool("RETRY_PROCESS_ENRICHMENT", False),
        help="Process enrichment. Env: RETRY_PROCESS_ENRICHMENT=true/false",
    )

    parser.add_argument(
        "--case-numbers",
        type=str,
        default=env_str("RETRY_CASE_NUMBERS", None),
        help="Comma-separated case numbers to filter. Env: RETRY_CASE_NUMBERS",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=env_int("RETRY_LIMIT", None),
        help="Maximum number of records to process. Env: RETRY_LIMIT",
    )

    parser.add_argument(
        "--skip-doc-analysis",
        action="store_true",
        default=env_bool("SKIP_DOC_ANALYSIS", False),
        help="Skip document analysis filtering for enrichment. Env: SKIP_DOC_ANALYSIS=true/false",
    )

    parser.add_argument(
        "--upload-downloads-to-gcs",
        action="store_true",
        default=env_bool("UPLOAD_DOWNLOADS_TO_GCS", True),
        help="Upload downloaded PDFs to GCS bucket. Env: UPLOAD_DOWNLOADS_TO_GCS=true/false",
    )

    return parser.parse_args()


def _build_config(args: argparse.Namespace) -> retry_processor.RetryConfig:
    """Build RetryConfig from parsed arguments."""
    # Validate required fields
    if not args.dataset_id:
        raise SystemExit("--dataset-id or BIGQUERY_DATASET_ID environment variable is required")
    if not args.table_id:
        raise SystemExit("--table-id or BIGQUERY_TABLE_ID environment variable is required")
    
    output_dir = Path(args.output_dir).expanduser().resolve()
    prompts_path = Path(args.prompts_path).expanduser().resolve() if args.prompts_path else None
    
    case_numbers = None
    if args.case_numbers:
        case_numbers = [cn.strip() for cn in args.case_numbers.split(",") if cn.strip()]

    return retry_processor.RetryConfig(
        dataset_id=args.dataset_id,
        table_id=args.table_id,
        output_dir=output_dir,
        prompts_path=prompts_path,
        max_enrichment_concurrency=max(1, int(args.max_enrichment_concurrency)),
        max_pdf_analysis_concurrency=max(1, int(args.max_pdf_analysis_concurrency)),
        upload_downloads_to_gcs=bool(args.upload_downloads_to_gcs),
        gcs_bucket_name=args.gcs_bucket_name,
        process_download=bool(args.process_download),
        process_pdf_analysis=bool(args.process_pdf_analysis),
        process_enrichment=bool(args.process_enrichment),
        case_numbers=case_numbers,
        limit=args.limit,
        skip_doc_analysis=bool(args.skip_doc_analysis),
    )


def _configure_logging(level: str) -> None:
    """Configure logging."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        force=True,
    )


def main() -> None:
    """Entry point for retry processor CLI."""
    args = _parse_args()
    _configure_logging(args.log_level)
    config = _build_config(args)

    # Validate that at least one process flag is set
    if not (config.process_download or config.process_pdf_analysis or config.process_enrichment):
        logging.error("At least one process flag must be set: --process-download, --process-pdf-analysis, or --process-enrichment")
        sys.exit(1)

    processor = retry_processor.RetryProcessor(config)
    try:
        result = processor.process()
        
        logger = logging.getLogger(__name__)
        logger.info(
            "Retry processing completed | processed=%d download_success=%d download_failed=%d "
            "pdf_success=%d pdf_failed=%d enrichment_success=%d enrichment_failed=%d updated=%d errors=%d",
            result.records_processed,
            result.download_successful,
            result.download_failed,
            result.pdf_analysis_successful,
            result.pdf_analysis_failed,
            result.enrichment_successful,
            result.enrichment_failed,
            result.records_updated,
            len(result.errors),
        )
        
        if result.errors:
            logger.warning("Errors encountered: %s", "; ".join(result.errors))
            sys.exit(1)
    except KeyboardInterrupt:
        logging.getLogger(__name__).warning("Retry processing interrupted by user.")
        sys.exit(130)
    except Exception as exc:
        logging.getLogger(__name__).exception("Retry processing failed: %s", exc)
        raise


if __name__ == "__main__":
    main()

