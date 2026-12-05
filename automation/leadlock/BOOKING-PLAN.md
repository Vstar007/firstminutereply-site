# Booking into the client's job software (plan, not built)

Goal: a lead that LeadLock answers also shows up in the contractor's job software as a new customer and job request, so the office books it there without retyping.

Not built yet because each system needs the client's own account and approval to connect. Build it for the first client who asks, in the system they use.

| System | How LeadLock would connect | What the client needs | Effort |
|---|---|---|---|
| **Jobber** | Jobber's public API (GraphQL). Create a client and a request from S3's lead row | Any paid Jobber plan. They approve the "LeadLock" app once (OAuth) | About 1 day. Easiest of the three |
| **Housecall Pro** | Housecall Pro API. Create a customer and a lead or job | The MAX plan (API access is only on that plan). An API key from their settings | About 1 day |
| **ServiceTitan** | ServiceTitan API. Create a customer, location and booking | ServiceTitan approves us as an integration partner first. That takes weeks | 2 to 3 days after approval |

## How it would work
1. New Clients fields: `job_software` (jobber, housecall, servicetitan or blank) and the connection details. Keys go in Make's encrypted connections, never in Airtable.
2. S3 adds one step after "Log lead to Airtable": if `job_software` is set, create the customer and request there. On error, alert S6 and carry on. The lead's text and the contractor's alert never wait on it.
3. The Airtable lead row gets the job software's id, so a repeat lead isn't created twice.
4. Watch check: "Job software sync: N leads in 24 h, N synced".

## Before building
- Ask the client which system and plan they're on. If it's Housecall Pro without MAX or ServiceTitan without partner approval, offer the email alert instead: S3 already emails and texts them every lead.
- Test with a sandbox or a test customer only, never a real customer record.
