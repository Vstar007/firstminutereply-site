# LeadLock cloud monitor

The Morning and Night Review, run by GitHub Actions instead of the PC. It keeps running and emailing you if the PC is off, broken, lost or stolen.

- **What it runs:** `scripts/leadlock_cloud_review.py`. That's the same checks as `leadlock_watch.py all` plus the 15-row table from [CHECKS.md](../CHECKS.md).
- **Where:** a **private** GitHub repo, `firstminutereply-monitor`, with [review.yml](review.yml) as `.github/workflows/review.yml`. Each run fetches the latest reviewed code from the public site repo, so the monitor always runs the current checks.
- **When:** about 8:45 AM and 9:00 PM Mountain time (one hour later in summer). The "Run workflow" button runs it on demand.
- **Output:** an email to you ("LeadLock Morning Review: N OK, N WATCH, N BROKEN"), the subject starting with URGENT when something is BROKEN. The same report shows on the run's page in GitHub. A failed run also triggers GitHub's own failure email.
- **Read-only:** it changes nothing in Make, Twilio, Airtable or the site.

## What differs from the PC review
- It has no copy of the live keys. So the "live key found in a file" scan (which compares exact key values against your AI-Business files) stays on the PC. The cloud still fails on any key-shaped text in the repo or on the website.
- There is no Anthropic key. Today's S11 test lead proves the live Anthropic key works.
- There is no audit. It runs in the PC Morning Review, or when you type `/audit`.

## Keys: separate, read-only, monitor-only
Each monitor key is new, named "LeadLock monitor", and can only read. If the monitor is ever compromised, revoke these keys; LeadLock itself keeps running. Save each one in Bitwarden. Paste each one only into GitHub's secret page, never into chat or a file.

| GitHub secret | Where to make it | Access to choose |
|---|---|---|
| `MAKE_API_TOKEN` | Make: profile picture, Profile, API access, Add token | Scopes `scenarios:read`, `hooks:read` and `organizations:read` only (the last one is for the "Make subscription paid" check; without it that line says HTTP 401) |
| `AIRTABLE_TOKEN` | airtable.com/create/tokens, Create token | Scopes `data.records:read` and `schema.bases:read`; access: the LeadLock base only |
| `TWILIO_ACCOUNT_SID` | Twilio Console home page (starts AC) | Not a secret, but store it here |
| `TWILIO_API_KEY` / `TWILIO_API_SECRET` | Twilio: Account, API keys and tokens, Create API key | Type **Standard**. A Restricted key was tried on 2026-12-04 and couldn't read phone numbers, dialing permissions, usage triggers or the balance |
| `RESEND_KEY` | Resend: API Keys, Create | **Sending access**, domain firstminutereply.com |
| `OWNER_EMAIL` | (your email) | Where the reviews go |

## Set it up (about 20 minutes)
1. **Create the repo.** github.com/new: name `firstminutereply-monitor`, **Private**, tick "Add a README". Create it.
2. **Add the workflow.** In the new repo: Add file, Create new file, name it `.github/workflows/review.yml`. Paste the contents of [review.yml](review.yml). Commit. (Or ask Claude to push it once `gh auth login` is done.)
3. **Add the 7 secrets.** Repo Settings, Secrets and variables, Actions, New repository secret, one for each row above.
4. **Test it.** Actions tab, LeadLock review, Run workflow. Within about 3 minutes you should get the email. Tell Claude, and it will check the run.
5. **Failure emails.** github.com/settings/notifications, Actions: tick "Only notify for failed workflows" and email.
