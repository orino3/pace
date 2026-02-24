### PACER Legal Data Integration

**API Endpoints:**

| Endpoint | Method | Purpose | Rate Limit |
| --- | --- | --- | --- |
| PACER Case Locator API | GET | Query cases by nature of suit codes | TBD by developer |
| PACER Docket API | GET | Retrieve case details and documents | $0.10/page |

**Target Cases:**

- Nature of Suit Code 446: "Americans with Disabilities - Other" (web accessibility)

**Data to Extract:**

- Case number and filing date
- Defendant company name (primary target)
- Court and jurisdiction (federal district)
- **Business operating state** (extract from court location or case details)
- Case status (active/pending/settled/dismissed)
- Plaintiff name and attorney
- Brief case description/allegations
- PACER case URL
