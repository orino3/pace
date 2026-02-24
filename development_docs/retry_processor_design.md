# Retry/Reprocessing Component Design Document

## Overview

This document outlines the design for a retry/reprocessing component that can process failed pipeline stages for records stored in BigQuery. The component will check status fields, reprocess failed stages, and update BigQuery with results.

## Goals

1. **Modularity**: Extract stage processing logic from `PipelineOrchestrator` into reusable components
2. **DRY Principle**: Eliminate code duplication between main pipeline and retry processor
3. **Flexibility**: Support selective reprocessing (download, pdf_analysis, enrichment)
4. **Data Consistency**: Maintain data format consistency between BigQuery and internal data models
5. **Status Tracking**: Use existing status fields in BigQuery to determine what needs reprocessing

## Current Architecture Analysis

### Existing Components

1. **PipelineOrchestrator** (`src/main.py`)
   - Orchestrates 5 stages: PACER scraper, document download, PDF analysis, LLM enrichment, CSV generation
   - Stage methods: `_run_pacer_scraper()`, `_run_document_download()`, `_run_pdf_analysis()`, `_run_enrichment()`
   - Uses internal state (`self.config`, `self.cost_tracker`, `self.logger`)
   - Returns `PipelineResult` with comprehensive stage results

2. **Data Models**
   - `CaseRecord` (PACER data)
   - `EnrichmentRecord` (LLM enrichment data)
   - `CSVRow` (final output format, matches BigQuery schema)
   - `DownloadResult` (document download results)

3. **Status Fields in CSVRow**
   - `pacer_scraper_status`: "Success" | "Failed"
   - `document_download_status_pipeline`: "Success" | "Failed" | "Skipped"
   - `pdf_analysis_status`: "Success" | "Failed" | "Skipped"
   - `llm_enrichment_status_pipeline`: "Success" | "Failed" | "Skipped"
   - `csv_generation_status`: "Success" | "Failed"

4. **BigQuery Integration**
   - `bigquery_uploader.py`: Handles uploads (insert only, no updates)
   - Uses `case_number` + `filing_date` as unique identifier

## Proposed Architecture

### 1. Stage Processor Abstraction

**New Module: `src/stage_processors.py`**

Extract stage processing logic into independent, reusable processor classes:

```python
@dataclass
class StageProcessorConfig:
    """Configuration shared across all stage processors."""
    output_dir: Path
    prompts_path: Optional[Path]
    max_concurrency: int
    upload_downloads_to_gcs: bool
    gcs_bucket_name: Optional[str]
    cost_tracker: Optional[cost_tracker.CostTracker]
    logger: logging.Logger

class DocumentDownloadProcessor:
    """Handles document download processing."""
    def process(
        self, 
        cases: List[pacer_scraper.CaseRecord],
        config: StageProcessorConfig
    ) -> Dict[str, Any]:  # Returns download_results dict
    
class PDFAnalysisProcessor:
    """Handles PDF analysis processing."""
    def process(
        self,
        download_results: Dict[str, Any],
        config: StageProcessorConfig
    ) -> Dict[str, Dict[str, Any]]:  # Returns doc_analysis_results dict
    
class EnrichmentProcessor:
    """Handles LLM enrichment processing."""
    def process(
        self,
        cases: pacer_scraper.CaseBatch,
        doc_analysis_results: Dict[str, Dict[str, Any]],
        config: StageProcessorConfig
    ) -> llm_enricher.EnrichmentBatch:
```

**Benefits:**
- Logic can be reused by both `PipelineOrchestrator` and `RetryProcessor`
- Each processor is independently testable
- Clear separation of concerns

### 2. Data Converter Module

**New Module: `src/data_converters.py`**

Convert between BigQuery format (CSVRow) and internal domain models:

```python
class DataConverter:
    """Converts between CSVRow and domain models."""
    
    @staticmethod
    def csv_row_to_case_record(csv_row: csv_generator.CSVRow) -> pacer_scraper.CaseRecord:
        """Convert CSVRow to CaseRecord."""
        # Parse filing_date from string
        # Extract all CaseRecord fields from CSVRow
        
    @staticmethod
    def csv_row_to_case_batch(csv_rows: List[csv_generator.CSVRow]) -> pacer_scraper.CaseBatch:
        """Convert list of CSVRow to CaseBatch."""
        
    @staticmethod
    def update_csv_row_from_download_result(
        csv_row: csv_generator.CSVRow,
        download_result: Any,
        status: str
    ) -> csv_generator.CSVRow:
        """Update CSVRow with download result and status."""
        
    @staticmethod
    def update_csv_row_from_doc_analysis(
        csv_row: csv_generator.CSVRow,
        doc_analysis: Dict[str, Any],
        status: str
    ) -> csv_generator.CSVRow:
        """Update CSVRow with PDF analysis result and status."""
        
    @staticmethod
    def update_csv_row_from_enrichment(
        csv_row: csv_generator.CSVRow,
        enrichment: llm_enricher.EnrichmentRecord,
        status: str
    ) -> csv_generator.CSVRow:
        """Update CSVRow with enrichment result and status."""
```

**Benefits:**
- Single source of truth for data conversions
- Handles date parsing, field mapping, status updates
- Reusable across components

### 3. BigQuery Reader Module

**New Module: `src/bigquery_reader.py`**

Read and update records in BigQuery:

```python
def read_csv_rows_from_bigquery(
    dataset_id: str,
    table_id: str,
    case_numbers: Optional[List[str]] = None,
    status_filter: Optional[Dict[str, str]] = None,
    limit: Optional[int] = None
) -> List[csv_generator.CSVRow]:
    """
    Read CSVRow objects from BigQuery.
    
    Args:
        dataset_id: BigQuery dataset ID
        table_id: BigQuery table ID
        case_numbers: Optional list of case numbers to filter
        status_filter: Optional dict like {"document_download_status_pipeline": "Failed"}
        limit: Optional limit on number of records
    
    Returns:
        List of CSVRow objects
    """

def update_csv_rows_in_bigquery(
    csv_rows: List[csv_generator.CSVRow],
    dataset_id: str,
    table_id: str
) -> bool:
    """
    Update existing records in BigQuery.
    
    Uses MERGE statement to update records based on case_number + filing_date.
    Only updates fields that have changed.
    
    Returns:
        True if update succeeded, False otherwise
    """
```

**Note:** BigQuery doesn't support traditional UPDATE statements efficiently. We'll use:
- Option 1: DELETE + INSERT (for small batches)
- Option 2: MERGE statement (recommended for larger batches)
- Option 3: Use `insert_rows_json` with `write_disposition=WRITE_APPEND` and handle duplicates in queries

### 4. Retry Processor

**New Module: `src/retry_processor.py`**

Main component that orchestrates retry/reprocessing:

```python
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
    case_numbers: Optional[List[str]] = None  # Filter specific cases
    limit: Optional[int] = None  # Limit number of records to process

class RetryProcessor:
    """
    Processes failed pipeline stages for records in BigQuery.
    """
    
    MAX_RETRY_LIMIT = 3
    
    def __init__(self, config: RetryConfig):
        self.config = config
        self.logger = logging.getLogger(self.__class__.__name__)
        self.cost_tracker = cost_tracker.CostTracker(run_date=date.today())
        
    def _increment_retry_counter(self, csv_row: csv_generator.CSVRow) -> csv_generator.CSVRow:
        """
        Increment enrichment_retry counter if under limit.
        
        Returns:
            Updated CSVRow with incremented counter
        """
        current_retry = csv_row.enrichment_retry
        if current_retry < self.MAX_RETRY_LIMIT:
            csv_row.enrichment_retry = current_retry + 1
            self.logger.debug(f"Incremented retry counter for {csv_row.case_number}: {current_retry} -> {csv_row.enrichment_retry}")
        else:
            self.logger.warning(f"Retry limit reached for {csv_row.case_number} (current: {current_retry})")
        return csv_row
        
    def process(self) -> RetryResult:
        """
        Main entry point: read from BigQuery, process failed stages, update BigQuery.
        
        Returns:
            RetryResult with statistics
        """
        # 1. Read CSVRow objects from BigQuery
        # 2. Filter by status fields based on process_* flags AND enrichment_retry < 3
        # 3. Convert CSVRow to domain models
        # 4. Process each stage using StageProcessors
        # 5. Update CSVRow objects with results:
        #    - Update status fields based on processing results
        #    - Increment enrichment_retry if any stage fails
        #    - Always increment for enrichment stage
        # 6. Update BigQuery with new data
        # 7. Return statistics
```

**Processing Flow:**

```
1. Read from BigQuery
   ↓
2. Filter records (by status + process flags)
   ↓
3. Convert CSVRow → CaseRecord (for each record)
   ↓
4. Group by stage to process:
   - Document Download: Filter where document_download_status_pipeline IN ["Failed", "Skipped"]
   - PDF Analysis: Filter where pdf_analysis_status IN ["Failed", "Skipped"] AND has download
   - Enrichment: Filter where llm_enrichment_status_pipeline IN ["Failed", "Skipped"]
   ↓
5. Process each stage (using StageProcessors)
   ↓
6. Update CSVRow objects with results and new status
   ↓
7. Update enrichment_retry counter:
   - Increment if any stage fails during retry
   - Increment for enrichment stage regardless of success/failure
   - Only increment if current value < 3 (max retry limit)
   ↓
8. Write back to BigQuery (MERGE/UPDATE)
   ↓
9. Return statistics
```

### 5. Refactored PipelineOrchestrator

**Changes to `src/main.py`:**

```python
class PipelineOrchestrator:
    def __init__(self, config: PipelineConfig):
        # ... existing code ...
        # Create stage processors
        self.download_processor = DocumentDownloadProcessor()
        self.pdf_processor = PDFAnalysisProcessor()
        self.enrichment_processor = EnrichmentProcessor()
        
    def _run_document_download(self, batch: CaseBatch) -> Dict[str, Any]:
        """Delegate to DocumentDownloadProcessor."""
        processor_config = self._create_processor_config()
        return self.download_processor.process(batch.records, processor_config)
    
    def _run_pdf_analysis(self, download_results: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """Delegate to PDFAnalysisProcessor."""
        processor_config = self._create_processor_config()
        return self.pdf_processor.process(download_results, processor_config)
    
    def _run_enrichment(self, batch: CaseBatch, doc_analysis: Dict) -> EnrichmentBatch:
        """Delegate to EnrichmentProcessor."""
        processor_config = self._create_processor_config()
        return self.enrichment_processor.process(batch, doc_analysis, processor_config)
    
    def _create_processor_config(self) -> StageProcessorConfig:
        """Create shared processor configuration."""
        return StageProcessorConfig(
            output_dir=self.output_root,
            prompts_path=self.config.prompts_path,
            max_concurrency=self.config.max_enrichment_concurrency,
            upload_downloads_to_gcs=self.config.upload_downloads_to_gcs,
            gcs_bucket_name=self.config.gcs_bucket_name,
            cost_tracker=self.cost_tracker,
            logger=self.logger,
        )
```

## Implementation Plan

### Phase 1: Extract Stage Processors

1. Create `src/stage_processors.py`
2. Move logic from `PipelineOrchestrator._run_document_download()` → `DocumentDownloadProcessor.process()`
3. Move logic from `PipelineOrchestrator._run_pdf_analysis()` → `PDFAnalysisProcessor.process()`
4. Move logic from `PipelineOrchestrator._run_enrichment()` → `EnrichmentProcessor.process()`
5. Update `PipelineOrchestrator` to use processors
6. Test that main pipeline still works

### Phase 2: Data Converters

1. Create `src/data_converters.py`
2. Implement `csv_row_to_case_record()`
3. Implement `csv_row_to_case_batch()`
4. Implement update methods for each stage
5. Add unit tests for conversions

### Phase 3: BigQuery Reader/Updater

1. Create `src/bigquery_reader.py`
2. Implement `read_csv_rows_from_bigquery()`
3. Implement `update_csv_rows_in_bigquery()` using MERGE
4. Test with sample data

### Phase 4: Retry Processor

1. Create `src/retry_processor.py`
2. Implement `RetryProcessor.process()`
3. Add CLI entry point
4. Integration tests

### Phase 5: CLI Integration

1. Add retry command to `src/main.py` or create `src/retry_cli.py`
2. Add configuration options
3. Documentation

## File Structure

```
src/
├── main.py                    # Main pipeline (refactored to use processors)
├── retry_processor.py        # NEW: Retry/reprocessing component
├── stage_processors.py        # NEW: Extracted stage processing logic
├── data_converters.py         # NEW: Data format conversions
├── bigquery_reader.py         # NEW: BigQuery read/update operations
├── bigquery_uploader.py       # Existing (no changes needed)
├── csv_generator.py           # Existing (no changes needed)
├── pacer_scraper.py           # Existing (no changes needed)
├── llm_enricher.py            # Existing (no changes needed)
├── pdf_analyzer.py            # Existing (no changes needed)
└── pacer_document_downloader.py  # Existing (no changes needed)
```

## Status Field Logic

### Document Download
- Check: `document_download_status_pipeline`
- Process if: `IN ["Failed", "Skipped"]` AND `pacer_url` is not empty AND `enrichment_retry < 3`
- Update fields: 
  - `document_download_status`, `document_download_error`, `document_page_count`, `document_file_path`, `document_download_status_pipeline`
  - `enrichment_retry`: Increment if processing fails (status remains "Failed")
  - If successful: Keep existing `enrichment_retry` value

### PDF Analysis
- Check: `pdf_analysis_status`
- Process if: `IN ["Failed", "Skipped"]` AND `document_download_status == "Success"` AND `document_file_path` is not empty AND `enrichment_retry < 3`
- Update fields: 
  - All `doc_analysis_*` fields, `pdf_analysis_status`
  - `enrichment_retry`: Increment if processing fails (status remains "Failed")
  - If successful: Keep existing `enrichment_retry` value

### Enrichment
- Check: `llm_enrichment_status_pipeline`
- Process if: `IN ["Failed", "Skipped"]` AND (has web claim OR `skip_doc_analysis` is True) AND `enrichment_retry < 3`
- Update fields: 
  - All enrichment fields (`defendant_website`, `business_industry`, etc.), `enrichment_status`, `enrichment_failure_reason`, `llm_enrichment_status_pipeline`
  - `enrichment_retry`: Always increment (regardless of success/failure) since this is the enrichment-specific retry counter

**Note**: The retry processor now handles both "Failed" and "Skipped" statuses. Records that were skipped in the initial pipeline run will be retried along with failed records.

## Retry Counter Update Logic

The `enrichment_retry` field tracks the total number of retry attempts across all stages. It is updated as follows:

### Update Rules

1. **Document Download Stage**:
   - ✅ **Success**: Keep existing `enrichment_retry` value (no increment)
   - ❌ **Failure**: Increment `enrichment_retry` (if < 3)

2. **PDF Analysis Stage**:
   - ✅ **Success**: Keep existing `enrichment_retry` value (no increment)
   - ❌ **Failure**: Increment `enrichment_retry` (if < 3)

3. **Enrichment Stage**:
   - ✅ **Success**: Increment `enrichment_retry` (if < 3) - tracks enrichment attempts
   - ❌ **Failure**: Increment `enrichment_retry` (if < 3)

### Implementation Details

```python
def _update_retry_counter(csv_row: CSVRow, stage: str, success: bool) -> CSVRow:
    """
    Update enrichment_retry counter based on stage and result.
    
    Args:
        csv_row: CSVRow to update
        stage: Stage name ("document_download", "pdf_analysis", "enrichment")
        success: Whether processing succeeded
    
    Returns:
        Updated CSVRow
    """
    if csv_row.enrichment_retry >= 3:
        return csv_row  # Already at max retry limit
    
    if stage == "enrichment":
        # Always increment for enrichment (tracks enrichment attempts)
        csv_row.enrichment_retry += 1
    elif not success:
        # Increment for failures in other stages
        csv_row.enrichment_retry += 1
    
    return csv_row
```

### Examples

**Example 1: Document Download Failure**
- Initial: `enrichment_retry = 0`, `document_download_status_pipeline = "Failed"`
- After retry (fails again): `enrichment_retry = 1`, `document_download_status_pipeline = "Failed"`
- After retry (succeeds): `enrichment_retry = 1`, `document_download_status_pipeline = "Success"` (no increment on success)

**Example 2: Enrichment Success**
- Initial: `enrichment_retry = 1`, `llm_enrichment_status_pipeline = "Failed"`
- After retry (succeeds): `enrichment_retry = 2`, `llm_enrichment_status_pipeline = "Success"` (incremented even on success)

**Example 3: Multiple Stage Failures**
- Initial: `enrichment_retry = 0`
- Document download fails: `enrichment_retry = 1`
- PDF analysis fails: `enrichment_retry = 2`
- Enrichment fails: `enrichment_retry = 3` (reaches limit)

## Error Handling

1. **Partial Failures**: If processing fails for some records, continue with others
2. **BigQuery Errors**: Log errors but don't fail entire batch
3. **Missing Dependencies**: Skip records that don't have required data (e.g., PDF analysis without download)
4. **Retry Limits**: Adding max retry limit (`enrichment_retry < 3`)
5. **Retry Counter Updates**: 
   - `enrichment_retry` is incremented when ANY stage fails during retry processing
   - For enrichment stage specifically: always increment (even on success) to track enrichment attempts
   - Counter is only incremented if current value < 3 (respects max retry limit)
   - Counter tracks total retry attempts across all stages, not just enrichment

## Configuration

### Environment Variables
- `BIGQUERY_DATASET_ID`: Dataset ID (required)
- `BIGQUERY_TABLE_ID`: Table ID (required)
- `RETRY_PROCESS_DOWNLOAD`: Process document downloads (default: false)
- `RETRY_PROCESS_PDF_ANALYSIS`: Process PDF analysis (default: false)
- `RETRY_PROCESS_ENRICHMENT`: Process enrichment (default: false)
- `RETRY_CASE_NUMBERS`: Comma-separated case numbers to filter (optional)
- `RETRY_LIMIT`: Maximum number of records to process (optional)

### CLI Arguments
```bash
python -m src.retry_processor \
  --dataset-id my_dataset \
  --table-id my_table \
  --process-download \
  --process-pdf-analysis \
  --process-enrichment \
  --case-numbers "1:24-cv-12345,1:24-cv-67890" \
  --limit 100
```

## Testing Strategy

1. **Unit Tests**: Each processor, converter, and reader
2. **Integration Tests**: Full retry flow with mock BigQuery
3. **End-to-End Tests**: Real BigQuery (test dataset)

## Migration Notes

- **Backward Compatibility**: Main pipeline continues to work unchanged
- **Gradual Migration**: Processors can be introduced incrementally
- **No Breaking Changes**: Existing code paths remain functional

## Open Questions

1. **BigQuery Update Strategy**: MERGE vs DELETE+INSERT vs append-only with deduplication in queries?
2. **Concurrency**: Should retry processor process records in parallel?
3. **Cost Tracking**: Should retry processor track costs separately or merge with main pipeline?
4. **Notification**: Should retry processor send notifications on completion?
5. **Scheduling**: Should retry processor run automatically or be manual?

## Success Criteria

1. ✅ Can read records from BigQuery
2. ✅ Can filter by status fields
3. ✅ Can process failed stages using same logic as main pipeline
4. ✅ Can update BigQuery with results
5. ✅ Code is modular and reusable
6. ✅ No code duplication between main pipeline and retry processor
7. ✅ Maintains data consistency

