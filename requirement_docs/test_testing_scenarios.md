## Success Cases

1. **New federal ADA lawsuit filed** → Captured within 24 hours, enriched with all fields, accurate industry/state
2. **Common company name (e.g., "ABC Corp")** → LLM correctly identifies right entity by analyzing location + context
3. **Website clearly shows industry** → LLM accurately classifies (e.g., restaurant as "Food Service - Casual Dining")
4. **Company operates in multiple states** → Correctly identifies primary operating state
5. **Website has accessibility issues** → Scan detects violations, scores appropriately (might be able to use accessibe internal scan tool)

## Edge Cases

1. **No website found for defendant** → Flags as failed enrichment with reason "No website found"
2. **Ambiguous company name** → Multiple businesses called "Main Street Café" in different states → Uses court location to disambiguate
3. **Industry unclear from website** → LLM analyzes deeply, provides best guess + lower confidence score
4. **Website behind login/paywall** → Logs partial enrichment, gets what's accessible
5. **State mismatch** → Court in CA but website shows TX address → Flags uncertainty, includes both
6. **API rate limit hit** → Implements exponential backoff, continues processing
7. **LLM returns unexpected format** → Parses flexibly, logs if JSON parse fails

## Failure Cases

1. **PACER API unavailable** → Logs error, retries 3x with backoff, sends alert if still failing
2. **LLM API timeout** → Retries once, if fails marks enrichment as partial, continues with other records
3. **Website completely down/404** → Logs as failed enrichment, moves to next record
4. **Enrichment API quota exceeded** → Stops enrichment, outputs partial CSV, alerts on cost