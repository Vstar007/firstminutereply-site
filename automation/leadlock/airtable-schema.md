# Airtable base: `LeadLock`

One base serves every contractor. Field names are case-sensitive and must match exactly; the Make blueprints address them by name. The scenarios write with `typecast: true`, so single-select options are created automatically the first time they are used.

## Table `Clients` (one row per contractor)

| Field | Type | Example | Used by |
|---|---|---|---|
| `client_id` | Single line text (primary) | `austin-air` | Form snippet, S1, S2 lookup. Lowercase letters, digits and `-` only |
| `business_name` | Single line text | `Austin Air & Plumbing` | Messages, email sender name |
| `trade` | Single line text | `HVAC and plumbing` | AI prompt |
| `city` | Single line text | `Austin, TX` | AI prompt |
| `owner_name` | Single line text | `Dana` | Contractor alerts |
| `owner_phone` | Phone | `+15125550100` | Contractor SMS / urgent call (E.164) |
| `owner_email` | Email | `dana@austinair.com` | Reply-to on lead emails, and where the email copy of each new-lead alert goes |
| `twilio_from` | Single line text | `+15125550199` | Sender number; also how S5 finds the client for an inbound text (E.164) |
| `from_email` | Email | `service@austinair.com` | Resend sender (its domain must be verified in Resend) |
| `booking_phone` | Single line text | `(512) 555-0100` | Shown to leads in messages |
| `response_promise` | Single line text | `within 15 minutes` | What the first text promises. Keep it honest |
| `timezone` | Single line text | `America/Chicago` | Quiet hours for follow-ups (IANA name) |
| `urgent_call` | Checkbox | ✓ | Score > 75 also places a phone call to the owner |
| `followup_enabled` | Checkbox | ✓ | S4 sends the 24h follow-up |
| `active` | Checkbox | ✓ | Unchecked = leads are ignored (paused or cancelled client) |
| `form_hosts` | Single line text | `austinair.com,www.austinair.com` | S1: comma-separated websites allowed to send this client's leads. Blank = all website leads rejected |
| `turnstile_secret` | Single line text | (blank) | S1: only for a contractor with their own Turnstile widget; blank uses the shared secret in `fmr_config` |
| `daily_cap` | Number (integer) | 50 | S1: leads per day before texting pauses (email only) and you're alerted. Blank = 50 |
| `alert_if_quiet_days` | Number (integer) | 7 | S11: text you if this client gets no leads for this many days. Blank = off |
| `forward_phone` | Phone | `+15125550111` | S7: where calls to the Twilio number ring first. Blank = `owner_phone` |
| `weekly_report` | Checkbox | ✓ | S8: send the Monday results report |
| `avg_job_value` | Currency | 1800 | S8: used to estimate the value of booked jobs. Blank = no dollar figure |
| `urgent_signals` | Long text | `water coming through the ceiling, a tree on the roof` | Trade profile, S3 prompt: what counts as an emergency (scores 80+). Blank = HVAC and plumbing list |
| `soon_signals` | Long text | `loose shingles, a small leak in heavy rain` | Trade profile, S3 prompt: repairs needed soon (50 to 79). Blank = HVAC and plumbing list |
| `job_examples` | Single line text | `Roof Leak, Shingle Repair or Roof Replacement` | Trade profile, S3 prompt: example job names for `service_type`. Blank = AC Repair, Water Heater Leak, Furnace Replacement or Drain Clog |
| `safety_rule` | Long text | `if the ceiling is sagging, tell them to stay out of that room` | Trade profile, S3 prompt: one extra safety instruction. The gas smell and carbon monoxide rule always applies. Blank = none |
| `oncall_phone` | Phone | `+17195550123` | S3: outside `business_hours`, the new-lead text and urgent call go here instead of `owner_phone`. Update it when the on-call tech changes. Blank = always `owner_phone` |
| `business_hours` | Single line text | `7-18` | S3: office hours in the client's `timezone`, start and end hour (24 h clock). Blank = always `owner_phone` |
| `lead_inbox` | Email | `office@austinair.com` | S12: the address Angi and Google send this client's lead emails to. Must match exactly |
| `marketplace_sms` | Checkbox | (unticked) | S12: tick only after checking the marketplace's terms allow texting its leads. Unticked = Angi and Google leads get email only, the contractor still gets the text and call |

## Table `Leads` (one row per captured lead)

The scenarios copy the client's details onto each lead, so S4 and S5 can work from the lead row alone.

| Field | Type | Written by |
|---|---|---|
| `name` | Single line text (primary) | S3 |
| `phone` | Single line text | S3 (E.164, or blank if invalid) |
| `email` | Email | S3 |
| `service` | Long text | S3: what the lead asked for |
| `message` | Long text | S3 |
| `zip` | Single line text | S3 |
| `source` | Single select: `website`, `facebook_ad`, `missed_call` | S3, S7 |
| `campaign` | Single line text | S3 (UTM campaign or ad name) |
| `client_id` | Single line text | S3 |
| `client` | Link to `Clients` | S3 |
| `business_name`, `twilio_from`, `owner_phone`, `owner_email`, `from_email`, `booking_phone`, `timezone` | Single line text | S3 (copied from Clients) |
| `status` | Single select: `Contacted`, `Replied`, `Followed Up`, `Booked`, `Dead`, `Opted Out` | S3, S4, S5, or you by hand |
| `lead_score` | Number (integer) | S3 |
| `urgency` | Single select: `HIGH`, `MEDIUM`, `LOW` | S3 |
| `service_type` | Single line text | S3 |
| `contractor_summary` | Long text | S3 |
| `sms_text` | Long text | S3: exact first SMS sent (audit trail) |
| `email_subject` | Single line text | S3 |
| `ai_used` | Single line text (`true`/`false`) | S3: `false` means the safe template was sent |
| `sms_ok` | Single line text (`true`/`false`) | S3: valid mobile number and SMS consent given |
| `consent_text` | Long text | S3: the consent wording the lead agreed to |
| `consent_at` | Single line text | S3 (ISO time) |
| `dedupe_key` | Single line text | S3 |
| `followup_enabled` | Single line text (`true` or blank) | S3 (copied from Clients) |
| `follow_up_count` | Number (integer) | S3 sets 0, S4 sets 1 |
| `followed_up_at` | Single line text | S4 |
| `last_reply` | Long text | S5 |
| `contractor_note` | Single line text | S5: from the contractor's reply code (Booked / Called, no answer / Not a fit). S7 writes "Text not delivered. Call them." when a missed-call text fails |
| `contractor_note_at` | Single line text | S5 (ISO time) |
| `replied_at` | Single line text | S5 |
| `received_at` | Single line text | S1/S2 (ISO time the lead arrived) |
| `logged_at` | Single line text | S3 (ISO time, just after the first text and email went out) |
| `response_seconds` | Formula: `IF(AND({received_at},{logged_at}),DATETIME_DIFF(DATETIME_PARSE({logged_at}),DATETIME_PARSE({received_at}),'seconds'))` | Airtable: how fast the lead was answered |
| `created_at` | Created time | Airtable |

## Table `Errors`

| Field | Type |
|---|---|
| `scenario` | Single line text (primary) |
| `step` | Single line text |
| `detail` | Long text |
| `lead_email` | Single line text |
| `lead_phone` | Single line text |
| `client_id` | Single line text |
| `created_at` | Created time |

## Views worth adding (optional)

- **Leads → Needs a call:** status = `Contacted` or `Followed Up`, sorted by `lead_score` descending.
- **Leads → AI fallback used:** `ai_used` = `false`. Check these weekly.
- **Errors → Last 7 days.**
- **Leads → Slow replies:** `response_seconds` > 60.

S10 deletes Leads older than 18 months and Errors older than 90 days (set in `fmr_config`). Before a contractor leaves, export their leads if they want a copy.
