## Daily CSV File Format

**Filename:** `accessibility_lawsuits_YYYY-MM-DD.csv`

**Required Columns:**

1. `case_number` - PACER case identifier
2. `filing_date` - Date lawsuit was filed (YYYY-MM-DD)
3. `defendant_name` - Company being sued
4. `defendant_website` - Company website URL
5. `business_industry` - **PRIMARY INDUSTRY** (CRITICAL FIELD)
6. `business_sub_industry` - Specific niche/vertical
7. `business_state` - **2-LETTER STATE CODE** (CRITICAL FIELD)
8. `business_model` - B2B/B2C/eCommerce/etc.
9. `company_size` - Employee count estimate
10. `court_district` - Federal court district
11. `case_status` - Active/Settled/Dismissed/Pending
12. `plaintiff_name` - Person/entity filing lawsuit
13. `plaintiff_attorney` - Law firm representing plaintiff
14. `case_description` - Brief description of allegations
15. `pacer_url` - Direct link to PACER case
16. `accessibility_score` - WCAG compliance level (A/AA/AAA or percentage)
17. `accessibility_violations` - Total violation count
18. `top_violations` - Top 3 violation types (comma-separated)
19. `tech_stack` - Website platform/CMS (if detected)
20. `contact_email` - General business email (if found)
21. `enrichment_status` - Success/Partial/Failed
22. `enrichment_failure_reason` - Why enrichment failed (if applicable)
23. `match_confidence_score` - 0-100% confidence in correct entity match
24. `processing_date` - Date this record was processed (YYYY-MM-DD)

**Example Row:**

```
"1:24-cv-12345","2025-11-10","Acme Retail Corp","https://acmeretail.com","Retail","Clothing & Apparel","NY","B2C/eCommerce","250-500","S.D.N.Y.","Active","John Doe","Disability Rights Law Firm LLP","Website inaccessible to screen readers","https://pacer.uscourts.gov/...","AA (Partial)","47","Missing alt text, Low contrast, No keyboard nav","Shopify","[info@acmeretail.com](mailto:info@acmeretail.com)","Success","","95","2025-11-11"
```

**Storage Location:**

- Local development: `/output/lawsuits/`
- Production GCP: Cloud Storage bucket `gs://accessibe-lawsuit-intel/daily-output/`