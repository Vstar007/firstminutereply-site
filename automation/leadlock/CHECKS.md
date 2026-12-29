# LeadLock checks: names and how to read each one

Every check has a short name. Ask for any of them with `/status <name>` (for example `/status health check`), or `/status` for all of them. Everything here is read-only.

Two reviews run on their own every day:
- **Morning Review** (about 8:45 AM): every check below, plus a short Audit verdict.
- **Night Review** (about 9:00 PM): every check again, and what changed since the morning.

Both save a summary to `AI-Business/LeadLock reports/review-YYYY-MM-DD-morning.md` or `-night.md`.

The same two reviews also run in the cloud (GitHub Actions, private repo `firstminutereply-monitor`), so they keep running and emailing you when the PC is off, broken or stolen. See [monitor/README.md](monitor/README.md). The cloud review covers checks 1 to 14; the full Audit and the exact live-key file scan stay on the PC.

## Always on (inside Make and Twilio, run even when the PC is off)

When they run: 1 on every lead; 2 the moment anything fails; 3 and 4 daily 8:00 AM; 5 daily 3:00 AM; 6 Mondays 8:00 AM; 7 always; 8 and 9 in the Morning and Night Review; 10 daily 9:21 AM; 11 daily 5:13 PM until Dec 10; 12 on their dates; 13 before each client's first lead (the reviews run it for every paying client); 14 on demand; 15 short verdict every Morning Review, full on `/audit`.

| # | Name | What it does | Where its status comes from |
|---|---|---|---|
| 1 | **Lead Guard** | The safety gates every lead passes: active client, Turnstile, honeypot, allowed form site, duplicates, daily cap, consent, mobile check, cleaned lead text, checked AI reply, no dashes, fallback template, retries, STOP handling, one follow-up per lead | Ops Watch lines for S1, S3, S4, S5, S7, S12 plus Security Watch "Deployed scenarios match the reviewed code" |
| 2 | **Error Alarm** | S6 texts and emails you the moment any scenario fails | Ops Watch "S6 error alert" and "Errors logged in 24 h" |
| 3 | **Health Check** | S11 sends a test lead through the whole system every morning at 8:00 | Ops Watch "S11 health check" and "End-to-end test lead" |
| 4 | **Balance Alarm** | S11 emails you when the Twilio balance is under $10 | Ops Watch "Twilio balance" and "Make subscription paid" (the bill check runs in the Morning and Night Review) |
| 5 | **Data Cleanup** | S10 deletes old leads and errors every night at 3:00, as the privacy policy promises | Ops Watch "S10 data retention" |
| 6 | **Weekly Report** | S8 sends each client their results every Monday at 8:00 | Ops Watch "S8 weekly report" |
| 7 | **Spend Alarm** | Twilio alerts at $20 spent in a day | Security Watch "Twilio daily spending alarm" |

## Reviews (on the PC in the Claude app, and in the cloud monitor)

| # | Name | What it does | Where its status comes from |
|---|---|---|---|
| 8 | **Ops Watch** | Is everything on, running without errors, and answering leads fast. Also flags a failed Make payment with the date Make will suspend the account, and any Morning or Night Review the PC missed in the last 7 days. If the Make API key has expired, it shows one "Make access" line that says so and skips the Make checks instead of failing each one | `python scripts/leadlock_watch.py ops` |
| 9 | **Security Watch** | Is anything exposed or misconfigured: website, keys, Make, Twilio, client data, consent, email | `python scripts/leadlock_watch.py security` |
| 10 | **First Client Watch** | Daily 9:21 AM: balance under $5, and when the first client row appears, reminds you to upgrade Airtable, turn on auto-recharge, and make the website repo private (GitHub Pro first) | Scheduled task `leadlock-first-client-airtable-upgrade`, last run |
| 11 | **Clean Week** | Daily 5:13 PM until Dec 10: counts clean days for setup step 6.4 | Scheduled task `leadlock-a2p-approval-check`, last run |
| 12 | **Reminders** | Renewals and deadlines (support@ mailbox, domain, Facebook connection, key rotation, Colorado report, Make API key). Warns 14 days before, urgent from 3 days before and every day after until the date is updated. Dates are in `RENEWALS` in `scripts/leadlock_watch.py`; the domain date is read live | Ops Watch "Renewal:" lines |

## When you need them

| # | Name | What it does | How to run |
|---|---|---|---|
| 13 | **Go-Live Gate** | Must pass before a client's first real lead and before billing starts | `python scripts/leadlock_watch.py golive --client <id>` |
| 14 | **Spot Check** | One-off checks: keys, Twilio, texting approval, Airtable, balance, one lead | `python scripts/leadlock_verify.py <check>` |
| 15 | **Audit** | The 6-part skeptical owner audit, ending READY TO SELL or NOT READY | `/audit` |

## Report format (every review and every /status uses this)

Always show all of it, even when everything is OK. Never shorten it to "all good".

1. **Headline:** `<Morning Review | Night Review | Status> <date> <time>: N OK, N WATCH, N BROKEN`. Then one line: Twilio balance, real leads in 72 h, median reply seconds, active paying clients.
2. **All 15 checks:** one table with every row, in this order, even the ones that are fine:
   `# | Name | What it does | When it runs | Status | Latest result (with time)`.
   Copy "What it does" and "When it runs" from the tables above.
3. **Live tests and checks:** every line the watch printed, PASS, WARN and FAIL, grouped under OPS and SECURITY, exactly as printed. The end-to-end test lead line goes first under OPS.
4. **Scheduled tasks:** each one's last run (time, status, one-line summary) and next run.
5. **What to do:** one line for each WATCH or BROKEN. "Nothing to do" if there are none.
6. **Changed since the last review:** new problems, things fixed, balance and lead count change.
7. **Audit:** latest verdict (READY TO SELL or NOT READY) and its top 3 blockers.

## Status words

- **OK**: working, nothing to do.
- **WATCH**: working, but something needs attention soon (a WARN line, a low balance, a run that was skipped).
- **BROKEN**: not working or unsafe (any FAIL line, a task that failed, a scenario off). Fix today.
- **NOT RUN**: no result yet (for example the PC was off at that time).
