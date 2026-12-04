---
description: Check the status of every named LeadLock check (or one, by name). Read-only.
argument-hint: "[check name | morning | night]"
---

Check name asked for: "$ARGUMENTS" (empty means all of them).

The named checks are listed in `automation/leadlock/CHECKS.md`. Read it first.

Rules: read-only. Change nothing in Make, Twilio, Airtable, GitHub or any file, except saving the review summary below. Never print or ask for a key. Never text or call anyone.

Steps:
1. Run `$env:PYTHONIOENCODING="utf-8"; python scripts/leadlock_watch.py all` from the repo root (or `ops` / `security` alone when only one of those checks was asked for). Read its PASS / WARN / FAIL lines.
2. For First Client Watch, Clean Week and Reminders, read the scheduled tasks with `list_scheduled_tasks` and `list_task_runs` (last run status and summary). A skipped or stopped run is WATCH, a failed run is BROKEN.
3. Give each named check one status word (OK, WATCH, BROKEN, NOT RUN) using the "Where its status comes from" column in CHECKS.md. Go-Live Gate: say "not needed yet" while there are 0 active paying clients; otherwise run it for each paying client. Spot Check: "on demand".
4. Answer using the "Report format" section of CHECKS.md, in full: headline, all 15 rows (with What it does and When it runs), every live test line exactly as printed, scheduled tasks, what to do, changes, audit verdict. Never shorten it to "all good".
5. If a single name was asked for, show the headline, that check's row, and every live test line that belongs to it.
6. If "morning" or "night" was asked for, or nothing was asked for, save the full report to `C:\Users\Animv\OneDrive\Documents\AI-Business\LeadLock reports\review-YYYY-MM-DD-<morning|night>.md` (no names, emails or full phone numbers). For night, compare with that day's morning file and list what changed.
7. Audit: when nothing was asked for, follow the CLAUDE.md rule for status checks and run `/audit` after the table. When "morning" was asked for, give only a short audit verdict (READY TO SELL or NOT READY, top 3 blockers, what changed since the last audit). When "night" or a single name was asked for, skip the audit.

Write in plain, short sentences. No em dashes or en dashes.
