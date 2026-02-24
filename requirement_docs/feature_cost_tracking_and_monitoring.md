## Cost Tracking & Monitoring

**Daily Cost Breakdown Report:**

Generate `cost_report_YYYY-MM-DD.json` with:

```json
{
  "date": "2025-11-11",
  "cases_processed": 15,
  "enrichment_success_rate": 0.87,
  "api_costs": {
    "pacer": {
      "calls": 15,
      "pages_accessed": 75,
      "cost_usd": 7.50
    },
    "llm_api": {
      "calls": 45,
      "tokens_used": 125000,
      "cost_usd": 2.50
    },
    "axe_accessibility": {
      "scans": 13,
      "cost_usd": 0.00
    },
    "clearbit": {
      "calls": 13,
      "cost_usd": 1.30
    }
  },
  "total_daily_cost": 11.30,
  "cost_per_lead": 0.75,
  "failed_enrichments": 2,
  "failure_reasons": {
    "no_website_found": 1,
    "api_timeout": 1
  }
}
```