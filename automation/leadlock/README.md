# LeadLock: instant lead response for HVAC and plumbing contractors

LeadLock captures every lead from a contractor's website form or Facebook/Instagram Lead Ads. Within 60 seconds it texts and emails the lead with an AI-written reply. It alerts the contractor (and phones them for urgent jobs), logs everything in Airtable, and sends one follow-up 24 hours later if the lead hasn't replied. It runs on Make.com, with Claude, Twilio, Resend (email) and Airtable.

Setup steps: [SETUP.md](SETUP.md). Data model: [airtable-schema.md](airtable-schema.md). Other trades (roofing, electrical and more): [templates/trade-profiles.md](templates/trade-profiles.md). Angi and Google leads: S12 below and [SETUP.md](SETUP.md). Booking into Jobber, Housecall Pro or ServiceTitan: [BOOKING-PLAN.md](BOOKING-PLAN.md).

## How it flows

```
Website form ──▶ S1 Website Intake ──┐
FB Lead Ads ───▶ S2 Facebook Intake ─┼──▶ S3 Process Lead ──▶ SMS + email to lead
                                     │     (Claude scores      ──▶ SMS to contractor (+ call if score > 75)
                                     │      and writes)        ──▶ Airtable Leads row
Lead texts back ▶ S5 SMS Replies ────┘   (contractor texts 1/2/3 → lead marked Booked / no answer / Dead)
Missed call ────▶ S7 rings contractor 20s ──▶ no answer → text the caller + alert contractor + log lead
Mondays ────────▶ S8 Weekly Report ──▶ each contractor: leads, reply speed, missed calls caught, booked
Every hour ──────▶ S4 24h Follow-up ──▶ Claude follow-up ──▶ SMS + email ──▶ status = Followed Up
Any failure ─────▶ S6 Error Alert ──▶ owner SMS + email + Airtable Errors row
Daily ───────────▶ S10 Data Retention (delete old rows) · S11 Health Check (test lead + report)
```

| Scenario | Trigger | What it does | If it fails |
|---|---|---|---|
| S1 Website Intake | Webhook (public, called by the form) | Drops bots (honeypot, Cloudflare Turnstile), unknown or paused clients, and duplicates within 10 minutes. Checks the phone number is a real mobile with Twilio Lookup. Hands the clean lead to S3 | Leads from the website stop arriving. The site still shows success, so watch Make's run history |
| S2 Facebook Intake | Facebook Lead Ads "Watch leads" (ships as a test webhook) | Same checks as S1 without Turnstile, then hands off to S3 | Ad leads stop arriving |
| S2 FB - <client> | Facebook Lead Ads "New Lead" (instant), one per client Page | Same as S2; fields from the Instant Form, `client_id` fixed, text only if the consent checkbox answer comes back. Live for firstminutereply (scenario 7307917) | That Page's leads stop arriving. The Facebook connection expires every 60 days: reconnect it |
| S3 Process Lead | Internal webhook (secret key) | Claude scores the lead and writes the SMS, email and contractor summary. Messages are checked, then sent. The contractor gets the alert by text and by email (the email still arrives before their texting registration is approved). A ready-made template is used if Claude fails or its text fails the checks. The lead is logged | Each failed step reports to S6. The other steps still run |
| S4 24h Follow-up | Schedule, every 3 hours (every 60 minutes once Airtable is on a paid plan) | Finds leads still `Contacted` 24–72h after arrival, outside quiet hours (8am–9pm in the lead's time zone). Marks each `Followed Up` before sending, so nobody gets two | Follow-ups stop. Leads stay `Contacted` and will be picked up on the next healthy run |
| S5 SMS Replies | Twilio incoming-message webhook (secret token) | Marks the lead `Replied` (or `Opted Out` on STOP) so no follow-up goes out, and forwards the reply to the contractor. When the contractor texts `1` (booked), `2` (called, no answer) or `3` (not a fit), it updates their newest open lead. Adding the last 4 digits of the lead's phone (`1 0142`) picks a specific lead. `ONCALL <number>` / `ONCALL OFF` from the owner phone sets or clears the after-hours on-call phone | Replies aren't forwarded and follow-ups may go to people who replied |
| S7 Missed-Call Text-Back | Twilio incoming-call webhook (secret token) | Rings the contractor (`forward_phone`) for 20 seconds. When they pick up they hear "press 1 to take it"; only a 1 connects the call. If nobody answers, they decline, or their voicemail picks up (no 1 pressed), it texts the caller once per 24h (no landlines), waits 10 seconds to see if the text was delivered, tells the contractor the real result ("Our text did NOT go through. Call them now." if it failed) and logs a `missed_call` lead. Landlines aren't texted; the contractor is told to call them. No follow-up sequence. **Our own line only (`firstminutereply`):** the caller must press a key before the phone rings, which stops robocalls; Ops Watch lists the numbers that didn't. Client lines ring straight through | Callers who hang up are lost again, the biggest leak for trades |
| S8 Weekly Report | Schedule, Mondays 8:00 | Texts and emails each contractor (with `weekly_report` on) last week's leads, average reply seconds, missed calls caught, and booked jobs with an estimated value | Contractors stop seeing proof it works, which drives cancellations |
| S6 Error Alert | Internal webhook (secret key) | Logs the problem and texts and emails the system owner | Silent failures. Make also emails you when a scenario errors |
| S10 Data Retention | Schedule, daily | Deletes Leads older than 18 months and Errors older than 90 days, as the privacy policy promises | Old personal data piles up past the stated retention |
| S11 Daily Health Check | Schedule, daily 8:00 | Sends a test lead through S3 and confirms it reached Airtable. Counts the last 24h of errors, emails you a daily report (texts you on problems), and texts you when a watched client goes quiet | You stop hearing that the system is healthy. A missing daily email is itself the alarm |
| S12 Marketplace Lead Emails | Make email address (private). The client's inbox forwards Angi, Google Local Services, Thumbtack and Yelp lead emails to it | Matches the client by `lead_inbox`, accepts only marketplace senders or the client, has Claude pull out the lead, then hands it to S3. The lead gets email (text only if `marketplace_sms` is ticked), the contractor gets the usual text and urgent call. Anything that isn't a lead is emailed to you. Off until a client uses it | Angi and Google leads sit in an inbox for hours |
| S13 Mystery Shop Logger | Make email address (private); the mystery-shop Gmail forwards to it | Sales prospecting only. Claude matches each forwarded reply (email, or a Google Voice text, missed call or voicemail notice) to one of the 10 shopped prospects and saves the first one per company in the `fmr_mystery_shop` data store. Unmatched contractor replies and Gmail's forwarding code are emailed to you. Off when no mystery shop is running | Reply times have to be logged by hand |

Owner for all scenarios: the FirstMinuteReply operator (system owner phone/email in the `fmr_config` data store).

## Security model

- **Where keys live.** Bitwarden holds the master copy, Make's `fmr_config` the live copy, and Windows Credential Manager the copy for the check scripts (`scripts/leadlock_secrets.py`). Keys rotate every 90 days; see "Key storage, security and rotation" in [SETUP.md](SETUP.md).
- **No secrets in code or blueprints.** Every key lives in the Make data store `fmr_config`, which is encrypted at rest and visible only to your Make team. The website holds only the public S1 webhook URL, a public `client_id` and the public Turnstile site key.
- **The public entry point is S1 only.** It first checks the client is active. It then verifies the Cloudflare Turnstile token server-side, confirms the token came from one of the client's own websites (`form_hosts`), and rejects duplicates. Past the client's `daily_cap` it stops texting and alerts you. Nothing gets texted until Twilio Lookup confirms a mobile number and the lead has ticked the SMS consent box.
- **Internal webhooks (S3, S6) need `internal_key`.** S5 needs `twilio_inbound_token` in its URL. Requests without them are dropped at the first filter.
- **Prompt-injection defense.**
  - Lead text is cleaned (quotes, backslashes, `<` `>` and control characters removed) and capped in length.
  - It is passed to Claude inside `<lead_data>` tags, under a fixed instruction to treat it as data.
  - Claude must answer in a fixed JSON schema (structured outputs).
  - The result is checked before sending (no links, length limits), and the template goes out if anything fails.
- **Account hardening (SETUP step 0a).** Two-factor login everywhere, Twilio texting limited to the US and Canada, a revocable Twilio API key instead of the main Auth Token, and spending limits on Twilio and Anthropic.
- **No silent failures.** A failed text or email is retried 3 times, 15 minutes apart (incomplete executions), and S6 alerts you. S11 runs an end-to-end test every morning.
- **Compliance.** SMS goes only to leads who ticked consent; the consent wording and time are stored per lead. Every SMS ends with "Reply STOP to opt out." STOP replies mark the lead `Opted Out`, and Twilio blocks further texts.

## Daily watch (every 24 hours)

`scripts/leadlock_watch.py all` is read-only. The "LeadLock Morning Review" (about 8:45 AM) and "LeadLock Night Review" (about 9:00 PM) scheduled tasks run it twice a day, after S11. Every check has a name: see [CHECKS.md](CHECKS.md), and ask for any with `/status <name>`. It saves a report with no lead names, emails or full phone numbers to `AI-Business/LeadLock reports/`, and exits 1 on any FAIL.

- **`ops`: is everything automated, running without errors, and doing its job?**
  - Every Make scenario is on and valid, with nothing queued and its schedule on time.
  - No failed runs in 24 h that haven't been followed by a successful run.
  - Today's S11 test lead went through S3 end to end.
  - Real leads from the last 72 h:
    - every lead was answered;
    - answer speed is under 60 s;
    - Claude wrote the reply, not the fallback template;
    - consented leads got their first text;
    - no 24 h follow-up was missed;
    - no texts failed or went undelivered.
  - No Errors rows.
  - Twilio balance, texting registration (A2P), Anthropic and Resend keys, and the website are all OK.
- **`security`: is anything exposed or misconfigured, especially as clients are added?**
  - Website:
    - private paths return 404;
    - HTTP redirects to HTTPS;
    - the certificate has days left;
    - the form has the consent checkbox and Turnstile.
  - No live key appears in the repo, on the site, or in any text file in AI-Business.
  - Resend key is sending-only, and the Airtable token reaches one base only.
  - Make:
    - only the expected webhooks exist;
    - every scenario has "Data is confidential" on;
    - every deployed scenario matches the reviewed blueprint (catches edits made directly in Make).
  - Twilio:
    - numbers point only at the S5 and S7 hooks, with the token;
    - outbound calls go only to the US and Canada;
    - the $20/day alarm is present.
  - Per client:
    - all required settings are present;
    - each lead is linked to exactly one client, with that client's own number and name;
    - no leads are processed for switched-off clients;
    - texts go only to consented leads, owners and the test number;
    - nobody is texted again after STOP.
  - SPF and DMARC are in place.
- **Capacity.** One Make Core plan (10,000 operations a month) serves every client. The forecast is about 30 operations per lead plus about 1,700 a month of fixed background runs. `ops` warns at 70% and fails at 90%. It also warns when a client reaches 80% of its included leads (Founding 75, Standard 100, Multi-location 300).
- **`golive --client ID`** is the gate before a client's first real lead; see SETUP Phase 7 step 7.
- **S11 Twilio balance alarm.** Each morning, S11 also reads the Twilio balance and emails you if it's under $10 or can't be read. It uses email because texts stop at $0.

## Cost and capacity

| Item | Estimate |
|---|---|
| Make operations | About 12 per website lead in S1, 15 in S3 and 10 in S4. Make Core (10,000 ops/mo) handles roughly 250 leads/month plus the hourly S4 schedule |
| Claude (`claude-sonnet-5-5`, low effort) | About 1.5k input + 400 output tokens per lead, well under $0.01 |
| Twilio | Lookup with line type about $0.008, plus 2–4 SMS segments per lead |

## Editing the scenarios

The blueprints are generated, so don't hand-edit the JSON files:

1. Change [`build_blueprints.py`](build_blueprints.py), or a prompt in [`prompts/`](prompts) or [`templates/`](templates).
2. Run `python automation/leadlock/build_blueprints.py`. It also checks every module reference, mapping and JSON body.
3. Re-import the changed scenario.

Prompt edits can also be made directly in the Claude HTTP module in Make, but they'll be overwritten by the next import.

Tests: [`scripts/leadlock_test.py`](../../scripts/leadlock_test.py) (see SETUP.md, step 9).
