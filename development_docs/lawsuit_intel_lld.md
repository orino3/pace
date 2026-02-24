# Lawsuit Intelligence Scraper – Low Level Design

## 1. Objective & Scope
- Automate daily acquisition of ADA web accessibility lawsuits (PACER nature codes 446/445), enrich each defendant with website intelligence, accessibility diagnostics, and operational metadata, then deliver a canonical CSV plus cost report.
- Guarantee that business industry and operating state are accurately derived via LLM-assisted analysis of lawsuit documents and live website content.

## 2. System Context & Execution Model
- **Daily trigger** via cron (local) or Cloud Scheduler (GCP) invokes a controller script (`src/main.py`) that executes four ordered batch scripts plus a shared cost tracker.
- Each script persists intermediate artifacts to `/output` for traceability and hands off via structured JSON contracts. Failures never halt the pipeline; rows with partial enrichment are marked and reasons are logged.
- External dependencies: PACER Case Locator & Docket APIs, Google/SerpAPI for website discovery, modern LLM provider, axe-core/WAVE scanner, optional Clearbit/Hunter/BuiltWith, cloud object storage for production delivery.

## 3. Component Design

### 3.1 Script 1 – PACER Scraper (`src/pacer_scraper.py`)
- **Inputs:** Scheduler event, `config/api_config.yaml` for credentials, optional last-run cursor.
- **Process Flow:**
  1. Query Case Locator for NOS codes 446/445 within last 24h window; honor PACER rate limits and $0.10/page charge tracking.
  2. For each case, call Docket API to pull party details and case metadata (case number, filing date, court district, plaintiff/attorney, case description).
  3. Extract defendant name(s) and derive initial operating state from court jurisdiction; fall back to docket text parsed with LLM prompt when ambiguous.
  4. Normalize data into `CaseRecord` objects and persist raw responses in `/output/raw/<YYYY-MM-DD>/cases/<case_number>.json`.
- **Outputs:** `cases_summary_YYYY-MM-DD.json` containing an array of normalized case records with fields:
  - `case_number`, `filing_date`, `defendant_name`, `court_district`, `case_status`, `plaintiff_name`, `plaintiff_attorney`, `case_description`, `pacer_url`, `initial_business_state`.
- **Error Handling:** Retries (exponential backoff) for PACER errors, fallback to cached docket pages when rate-limited, and structured failure logs capturing `case_number`, `error_type`, `message`.

### 3.2 Script 2 – Website Discovery (`src/website_finder.py`)
- **Inputs:** `cases_summary*.json`.
- **Process Flow:**
  1. Attempt to read website URL hints from case documents.
  2. Execute Google Custom Search (`[defendant] [court state] website`) and scrape top N domains.
  3. Use WHOIS/LLM check to verify domain ownership aligns with defendant metadata.
  4. Apply entity resolution prompt comparing PACER data vs website findings; capture `match`, `confidence`, `reason`.
- **Outputs:** `website_candidates_YYYY-MM-DD.json` with per-case entries:
  - `defendant_name`, `candidate_domains[]`, `selected_domain`, `entity_match_confidence`, `entity_match_reason`, `failure_reason` when <70% confidence.
- **Flags:** `no_website_found`, `ambiguous_match`, `domain_unreachable`.

### 3.3 Script 3 – Website Enrichment (`src/llm_enricher.py` + `src/accessibility_scanner.py`)
- **Inputs:** Case records + confirmed domain.
- **Submodules & Responsibilities:**
  - **Content Scraper:** Crawl homepage/about/contact; sanitize HTML, limit tokens; store raw text snippets per page.
  - **Industry Classifier (LLM):** Prompt per requirement with enumerated industry list, sub-industry, business model, confidence; output JSON validated against schema.
  - **Operating State Extractor:** Combine court info, website addresses, business registry API hits; run specialized LLM prompt returning two-letter state + confidence.
  - **Company Profile Extractor:** Estimate employee range (LLM heuristics + Clearbit), gather contact email/phone if available, detect CMS via BuiltWith.
  - **Accessibility Scanner:** Launch headless browser (Playwright) to run axe-core; capture `accessibility_score`, counts per severity, top 3 categories; optionally call WAVE API for redundancy.
- **Outputs:** `enrichment_YYYY-MM-DD.json` per defendant with:
  - `business_industry`, `business_sub_industry`, `business_model`, `match_confidence_score`, `operating_state`, `operating_state_confidence`, `company_size`, `tech_stack`, `contact_email`, `accessibility_score`, `accessibility_violations`, `top_violations[]`, `enrichment_status`, `enrichment_failure_reason`.
- **Failure Modes:** `website_blocked`, `llm_timeout`, `scanner_failed`; mark partial data while continuing pipeline.

### 3.4 Script 4 – CSV Generator (`src/csv_generator.py`)
- **Inputs:** Case summary JSON, website candidates, enrichment results.
- **Processing Steps:**
  1. Join data on `case_number` + `defendant_name`.
  2. Compute final `business_state` priority: enriched state if confidence ≥0.7, else fallback to court-derived.
  3. Populate all required CSV columns defined in `feature_csv_file_format_specification.md`; ensure strings sanitized (commas, quotes) and dates normalized.
  4. Set `enrichment_status` (Success/Partial/Failed) and `enrichment_failure_reason`.
  5. Write `accessibility_lawsuits_YYYY-MM-DD.csv` to `/output/lawsuits/` and upload to `gs://accessibe-lawsuit-intel/daily-output/` when production flag enabled.
- **Validation:** Schema check ensuring all 24 columns exist; log missing critical fields; produce companion manifest summarizing record counts and failure breakdowns.

### 3.5 Cost Tracker (`src/cost_tracker.py`)
- **Data Collection:** Every script emits `cost_event` objects `{service, action, units, cost_usd}`; tracker aggregates by date.
- **Report Generation:** Build `cost_report_YYYY-MM-DD.json` matching required structure (cases processed, enrichment rate, per-API costs, total cost, cost per lead, failure reasons).
- **Integration:** Controller writes report after CSV generation and optionally pushes to monitoring sink (e.g., BigQuery or Slack).

## 4. Data Contracts & Storage
- **Raw PACER JSON:** `/output/raw/.../cases/`.
- **Intermediate JSON:** `/output/intermediate/cases_summary.json`, `/output/intermediate/website_candidates.json`, `/output/intermediate/enrichment.json`.
- **Final CSV & Cost Report:** `/output/lawsuits/accessibility_lawsuits_YYYY-MM-DD.csv`, `/output/reports/cost_report_YYYY-MM-DD.json`.
- **Metadata:** Each file accompanied by `.meta` file capturing generation timestamp, script version, git SHA, and record counts for reproducibility.

## 5. Orchestration & Control Flow
1. **Scheduler** kicks off `main.py`.
2. `main.py` initializes logging, loads configs, instantiates cost tracker.
3. Sequentially invokes scripts; each returns status + pointers to generated artifacts.
4. If a script fails fatally, controller captures exception, sets downstream outputs to `enrichment_status=Failed`, and still attempts CSV generation using whatever data is available.
5. Upon completion, controller uploads outputs (if configured) and dispatches summary notification (email/Slack).

## 6. Error Handling, Logging, and Monitoring
- Central structured logger (JSON lines) with correlation ids per case; stored in `/output/logs/YYYY-MM-DD.log` and optionally shipped to Cloud Logging.
- Retry policies: network errors (3 attempts, exponential), LLM rate limits (respect provider guidance with jitter), PACER paid calls guarded by budget thresholds.
- Alerting: when enrichment success rate <80%, when no cases processed, or when API spend exceeds configured daily cap.

## 7. Configuration & Secrets
- `config/api_config.yaml` holds API keys (PACER, LLM, search, axe, optional providers); loaded via env-specific overlays.
- Feature flags for optional enrichments (tech stack, contact discovery) and for toggling production uploads.
- Secrets injected via environment variables or Secret Manager; never persisted in logs/artifacts.

## 8. Testing & Validation Hooks
- **Unit tests:** Mocked PACER responses, LLM prompt fixtures, accessibility scanner harness.
- **Integration tests:** Replay of archived cases to verify CSV contract.
- **Smoke test command:** `python src/main.py --dry-run --date 2025-11-11 --limit 3` to validate pipeline end-to-end without external API writes.

## 9. Open Questions / Follow-ups
- Confirm permissible search API (Custom Search vs SerpAPI) and budget limits.
- Decide retention policy for raw PACER documents and accessibility scans.
- Determine if additional nature of suit codes should be monitored in future iterations.

