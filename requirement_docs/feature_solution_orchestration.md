[Daily Trigger - Local Cron or Cloud Scheduler]
        ↓
[Script 1: PACER Scraper]
   - Query new cases (codes 446/445)
   - Extract defendant + court data
   - Extract business state from court jurisdiction
   - Parse case details with LLM if needed
   - Save raw case data (JSON)
        ↓
[Script 2: Website Discovery]
   - Google search for company websites
   - Validate domains against defendant info
   - Use LLM to verify entity match
        ↓
[Script 3: Website Enrichment (LLM-Powered)]
   - Scrape website content (homepage, about, contact)
   - LLM classifies industry (required)
   - LLM extracts/verifies operating state (required)
   - Run accessibility scan (axe-core/WAVE)
   - Determine tech stack
        ↓
[Script 4: CSV Generator]
   - Merge all enriched data
   - Calculate confidence scores
   - Output daily CSV with all fields
   - Generate cost tracking JSON