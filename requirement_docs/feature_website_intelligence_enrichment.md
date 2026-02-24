### Website Intelligence Enrichment

**CRITICAL: Use LLMs for Data Extraction & Analysis**

The developer MUST leverage large language models to:

- Parse unstructured lawsuit text to extract business details
- **Determine company industry from website content**
- **Verify business location/operating state**
- Classify business type (B2B, B2C, eCommerce, etc.)
- Extract structured data from messy website data and legal documents(potentially)
- Validate entity matches

**Required Data Points:**

- Company website URL (from lawsuit or web search)
- **Business Industry** (CRITICAL - e.g., Retail, Healthcare, Financial Services, Hospitality, Food Service, Real Estate, Education, Professional Services, Technology, Manufacturing, Transportation, Media/Entertainment, Government, Non-Profit)
- **Operating State(s)** (CRITICAL - primary state(s) of business operations)
- Company size (employee count estimate)
- Website accessibility score (automated WCAG scan)
- Technology stack (CMS/platform)
- Basic contact information (general email/phone)

**Enrichment Strategy:**

**Step 1: Find Company Website**

- Check lawsuit documents for website mentions
- Google search: "[Company Name] [State/City]"
- Verify domain ownership matches defendant
- Flag if no website found

**Step 2: Industry Classification (LLM-Powered)**

- Scrape website homepage, about page, and key pages
- **Use LLM to analyze content and classify industry**
- Example LLM prompt:

```
Based on this website content, classify this business's industry:

Website: [URL]
Homepage text: [scraped content]
About page: [scraped content]

Provide:
1. Primary Industry (choose from list: Retail, Healthcare, Financial Services, Hospitality, Food Service, Real Estate, Education, Professional Services, Technology, Manufacturing, Transportation, Media/Entertainment, Government, Non-Profit, Other)
2. Sub-industry (specific niche)
3. Business model (B2B, B2C, B2B2C, eCommerce, etc.)
4. Confidence score (0-100%)

Return as JSON.
```

**Step 3: State/Location Extraction (Multi-Source)**

- Primary: Extract from court jurisdiction in lawsuit
- Secondary: Parse company address from website footer/contact page
- Tertiary: Use business registry APIs if needed
- **Use LLM to parse addresses and extract state:**

```
Extract the primary business operating state from this information:
- Court location: [court district]
- Website address: [scraped address]
- Business registration: [if available]

Return the 2-letter state code and confidence score.
```

**Step 4: Website Accessibility Analysis**

- Run axe-core or WAVE automated scan
- Generate WCAG 2.1 compliance score (A, AA, AAA)
- Count total violations by severity (critical, serious, moderate, minor)
- List top 3 violation categories (e.g., "Missing alt text", "Low contrast", "Keyboard navigation")

**Enrichment APIs & Tools:**

- **Modern LLM API** (REQUIRED for LLM analysis)
- axe-core (via Puppeteer/Playwright) or WAVE API for accessibility
- Clearbit/[Hunter.io](http://Hunter.io) for basic company data (optional)
- BuiltWith API for tech stack (optional)

**Entity Resolution Logic:**

Critical: Verify we're enriching the correct business, not a different company with the same name.

1. Match website domain from lawsuit docs if available
2. Cross-reference company name + state + industry
3. **Use LLM to verify entity match:**

```
Determine if these refer to the same business entity:

Defendant in lawsuit:
- Name: [Company Name from PACER]
- Location: [Court District/State]
- Context: [Brief case description]

Website found:
- URL: [domain]
- Business name: [name on website]
- Location: [address from website]
- Industry: [determined industry]

Are these the same entity? Provide:
1. Match (Yes/No/Uncertain)
2. Confidence score (0-100%)
3. Reasoning

Return as JSON.
```

1. Flag matches with confidence <70% for manual review
2. Log specific reason for failed enrichments: "No website found", "Ambiguous match - multiple companies with same name", "Website defunct", "API error", etc.