**Design for GCP (even if developing locally):**

### Recommended Setup

**Option 1: Cloud Functions** (Simple, lower maintenance)

- Triggered by Cloud Scheduler (daily at 6 AM ET)
- Max runtime: 60 minutes (sufficient for 50 cases)
- Writes output to Cloud Storage
- Logs to Cloud Logging

**Option 2: Cloud Run** (More flexible, better for heavier workloads)

- Container-based, more control over environment
- Can scale if needed
- Same trigger/output pattern

**Developer must provide:**

- Recommended approach (Functions vs Run) with reasoning
- Estimated compute costs (should be <$10/month)
- Deployment configuration files (Dockerfile or function config)
- Step-by-step deployment guide