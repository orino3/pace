# Lawsuit Intel Scraper

Phase 1 proof-of-capability for AccessiBe: capture new ADA lawsuits (NOS 446) from PACER, enrich defendants with business intelligence using modern LLM tooling, and output daily CSV plus cost telemetry.

## Core Responsibilities
- Gather daily PACER filings (24h lookback, 6 AM ET run), extract case metadata, URLs, and infer operating state from court context.
- Discover and validate company websites via search + LLM-based entity matching (confidence scoring, failure reasons).
- Use LLMs for industry classification, business model, state verification, and structured parsing of lawsuit or website text (JSON outputs, prompts stored in `config/prompts.yaml`).
- Run automated WCAG scans (axe-core/WAVE) for accessibility score, violation counts, and top issues.
- Track all API usage/costs (PACER pages, LLM tokens, enrichment services) and emit `cost_report_YYYY-MM-DD.json`.

## Data Pipeline
1. `pacer_scraper.py` – query PACER Case Locator + Docket APIs (codes 446), apply retries/backoff, log costs, persist raw JSON.
2. `website_finder.py` – locate domains from filings or Google, verify ownership/state alignment, flag uncertain matches.
3. `llm_enricher.py` – scrape key webpages, run LLM prompts for industry, business model, location, tech stack parsing, and entity verification.
4. `accessibility_scanner.py` – execute axe-core/WAVE scans, summarize WCAG level, severity counts, top 3 violations.
5. `csv_generator.py` – merge enriched data into `output/accessibility_lawsuits_YYYY-MM-DD.csv` with the 24 required columns (case info, website, industry/sub-industry, state code, accessibility metrics, contact info, match confidence, processing date).
6. `cost_tracker.py` – aggregate per-API usage, compute daily totals (cost per lead, failure reasons), emit JSON report.

## Key Requirements
- **LLM usage is mandatory** for industry classification, operating-state confirmation, and entity matching; include confidence scores and handle fallback/error scenarios.
- Achieve ≥85% enrichment success, ≥90% industry accuracy, ≥95% state accuracy; flag <70% confidence rows.
- Implement robust error handling: retries, rate limiting (≤5 concurrent web fetches), and clear logging for PACER, LLM, and scanning steps.
- Store secrets outside code (env vars locally, Secret Manager in GCP). Configuration lives in `config/api_config.yaml` and `config/prompts.yaml`.

## Outputs
- Daily CSV (`/output/lawsuits/` locally) with all mandated fields, valid URLs, ISO dates, and standardized industry/state values.
- Daily cost JSON (`cost_report_YYYY-MM-DD.json`) summarizing cases processed, enrichment success rate, per-API costs, total daily cost, cost per lead, and failure reasons.

## Setup & Run

```bash
pip install -r requirements.txt
# Populate config/api_config.yaml with PACER, LLM, and other API credentials
python src/main.py
```

### Optional email delivery
- Set `SENDGRID_API_KEY`, `PIPELINE_EMAIL_RECIPIENTS` (comma-separated email addresses), and (optionally) `PIPELINE_EMAIL_SENDER`, or pass `--mailer-api-key`, `--email-recipients`, and `--email-sender` to `src.main`.
- When configured, the pipeline emails the generated CSV to all specified recipients in the same email thread via SendGrid after successful completion.

Scheduler (cron/Cloud Scheduler) should trigger the pipeline daily at 06:00 ET.

## Cloud Run Deployment

The provided `Dockerfile` plus `scripts/run_and_upload.py` encapsulate the pipeline for Cloud Run. The container:

1. Executes `python -m src.main --output-dir /app/output`.
2. Archives `/app/output` into a timestamped ZIP.
3. Uploads the ZIP to `gs://$GCS_BUCKET/YYYY/MM/DD/<archive>.zip` (or to `GCS_PATH` if explicitly set).

### Environment variables
- `GCS_BUCKET` – destination bucket name (no `gs://` prefix).
- `GCS_PATH` (optional) – override full object path. If omitted, the script auto-generates `YYYY/MM/DD/<archive>.zip`.
- `PIPELINE_ARGS` (optional) – extra CLI flags passed to `src.main` (for example `--lookback-days 3 --limit 50`).
- `OUTPUT_ARCHIVE_PREFIX` (optional) – custom archive filename prefix.
- `LOG_LEVEL` (optional) – defaults to INFO.

### Build & deploy
```bash
gcloud builds submit --tag gcr.io/PROJECT_ID/lawsuit-intel .

gcloud run deploy lawsuit-intel \
  --image gcr.io/PROJECT_ID/lawsuit-intel \
  --platform managed \
  --region us-central1 \
  --set-env-vars GCS_BUCKET=your-bucket-name,GCS_PATH="daily/${RUN_DATE}/output.zip" \
  --set-env-vars PIPELINE_ARGS="--lookback-days 3 --limit 100" \
  --timeout 900s \
  --memory 2Gi
```

## Deployment
- Container-ready via `Dockerfile`; optimized for Cloud Run (preferred) or Cloud Functions.
- Expect <$10/month compute; PACER/LLM costs estimated $0.65–$1.35 per case (validate with actuals).
- Log to stdout (captured by Cloud Logging) and document deployment + troubleshooting steps per PRD.
