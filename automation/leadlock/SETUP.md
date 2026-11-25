# LeadLock setup

**How this guide works.** The setup is split into 7 phases (0–6) and 31 steps, plus Phase 7, which you repeat for each new contractor. Do them in order, one at a time.

- Every step ends with **Done when**, which is how you know it's finished.
- **Verify** says how to check it: a command, or what to look for on screen.
- Don't start a step until the one before it is verified.
- Track progress on the **Setup progress** sheet in `AI-Business\LeadLock_Cost_Tracker.xlsx`. Each row stays Locked until the row above it is Verified.

**Ground rules.**
- You enter every key yourself, in each service's own website or in Make. Keys never go into this repo, the website, chat or a `.txt` file; they go only into your password manager.
- Verification commands read keys from environment variables that last only as long as the PowerShell window is open.

**Time.** Roughly 1–2 hours per phase. There is also one wait you can't speed up: Twilio's approval of the texting campaign (A2P 10DLC), which takes days to weeks. Phase 0 starts that clock, and Phases 1–2 fill the wait.

Commands assume a PowerShell window in the folder that holds this repo's `scripts/` folder. Until this branch is merged into `main`, that is `FirstminuteReply\.claude\worktrees\hvac-plumbing-lead-automation-7f8782`; after the merge, it's `FirstminuteReply` itself. Two helper scripts live in `scripts/`:
- `leadlock_verify.py` runs the checks in this guide.
- `leadlock_test.py` runs the end-to-end lead tests.

---

## Phase 0: Clean up and start the approval clock

Nothing gets built in this phase. It removes the exposed keys, protects the accounts, and gets the texting campaign approval moving.

### 0.1 Replace the exposed API keys
Four keys sit in plain-text files in `AI-Business`. A check on 2026-11-25 found:
- `ClaudeAPIKey.txt` is already dead.
- `Leadlock-Real API.txt` is a **live Anthropic key**.
- `AIrtable-Token.txt` and `Sengrid API Key.txt` are **live**.

Do the parts below in order. Each part has its own check, and you don't start the next part until it passes.

**Part A: set up a password manager**
1. Install **Bitwarden** (free) on your computer and phone, or use 1Password if you prefer.
2. Create the account with a long master password, a 4–5 word phrase you don't use anywhere else.
3. Turn on two-factor login in Bitwarden (Settings → Security → Two-step login → authenticator app).
4. Print the recovery code and keep it on paper, somewhere safe and off the computer.

This is the only place new keys ever go: never a file, email, chat or spreadsheet. Make one entry per key, holding:
- the key
- the date you created it
- its permissions
- where it's used, e.g. "Make → fmr_config → sendgrid_key"

> **Check A:** lock Bitwarden, then unlock it. It asks for the master password and then a two-factor code. The printed recovery code is stored away from the computer.

**Part B: new Anthropic key**
1. console.anthropic.com → **API Keys** → **Create Key**, named `LeadLock Make`.
2. Copy it straight into a new Bitwarden entry "Anthropic - LeadLock Make".
3. Then delete **every other** key in the list, including the one from `Leadlock-Real API.txt`.

> **Check B:** the Anthropic key list shows only `LeadLock Make`.

**Part C: new SendGrid key**
1. app.sendgrid.com → Settings → **API Keys** → **Create API Key**, named `LeadLock Make`.
2. Choose **Restricted Access**, and set only **Mail Send → Full Access**.
3. Copy the key into Bitwarden; SendGrid shows it only once.
4. Delete the old key.

> **Check C:** the SendGrid key list shows only `LeadLock Make`.

**Part D: new Airtable token**
1. Create a base named `LeadLock` if you don't have one; empty is fine.
2. Airtable → avatar → **Builder hub** → **Personal access tokens** → **Create token**, named `LeadLock Make`:
   - **Scopes:** `data.records:read`, `data.records:write`, `schema.bases:read`
   - **Access:** only the `LeadLock` base
3. Copy the token into Bitwarden.
4. Delete the old token.

> **Check D:** the token list shows only `LeadLock Make`.

**Part E: prove the swap worked (before deleting any files)**
1. Run the new-key check. Copy each value from Bitwarden into this PowerShell window. The values last only until you close it; nothing is saved.
   ```powershell
   $env:ANTHROPIC_API_KEY="(paste)"; $env:SENDGRID_KEY="(paste)"; $env:AIRTABLE_TOKEN="(paste)"
   python scripts/leadlock_verify.py new-keys
   ```
2. Run the old-key check. It reads the old keys from the `.txt` files and asks each service whether they still work. It prints no keys and changes nothing.
   ```powershell
   python scripts/leadlock_verify.py old-keys
   ```

> **Check E:**
> - `new-keys` prints `PASS: all three new keys work with the right permissions`. This proves you saved the right keys with the right limits.
> - `old-keys` prints `PASS: every old key is rejected`. This proves the old keys are really dead.
> - If either prints FAIL, fix that part before going on.

**Part F: delete the files**
1. Delete `ClaudeAPIKey.txt`, `Leadlock-Real API.txt`, `AIrtable-Token.txt` and `Sengrid API Key.txt`. Keep `All with AI.txt`; it holds no keys.
2. Empty the Windows Recycle Bin.
3. At onedrive.live.com → **Recycle bin**, delete the four files there too. OneDrive keeps deleted files for 30 days.

> **Check F:**
> - `python scripts/leadlock_verify.py keys-gone` prints `PASS: no plain-text key files found`.
> - The four files appear in neither recycle bin.

**Done when:** checks A–F have all passed.
**Verify:** paste the three PASS lines (from E and F) into the step's Evidence cell on the Setup progress sheet, then set Status to Verified.

### 0.2 Turn on two-factor login everywhere
**Do:** turn on two-factor login (an authenticator app, not SMS, where offered) on all 8 accounts: Make, Twilio, Anthropic, SendGrid, Airtable, Cloudflare, Meta Business and GitHub.
**Done when:** each account's security page shows two-factor login as on.
**Verify:** sign out of each account and back in; it asks for a code. Tick each account in the step's Notes cell on the Setup progress sheet.

### 0.3 Review existing subscriptions
**Do:** in the tracker's **Subscriptions** sheet, give every row an Action (Keep / Cancel / Update) and a renewal or trial-end date. Do the actions that don't depend on later steps:
- Namecheap email: keep or cancel
- Make trial: record the date it converts to paid
- fill in the domain renewal dates

Mark those rows Done = Yes.
**Done when:** the only rows still at Done = No are these three, each finished by a later step:
- Twilio A2P campaign (step 0.6)
- old Make scenario (step 6.2)
- Cloudflare Turnstile (step 0.4)

**Verify:** on the Subscriptions sheet, "Actions still open" shows 3.

### 0.4 Create the Cloudflare Turnstile widget
**Do:** in Cloudflare → Turnstile, choose **Add widget**:
- name: `LeadLock forms`
- hostnames: `firstminutereply.com` and `www.firstminutereply.com`
- mode: **Managed**

Save the **site key** (public, starts `0x4…`) and the **secret key** (private) in your password manager.
**Done when:** the widget is listed in Cloudflare with both hostnames.
**Verify:** send me the **site key** only. Never send the secret key.

### 0.5 Publish the consent checkbox on the live website
**Why now:** carriers check the live form for an SMS consent checkbox before approving a texting campaign. A missing checkbox is the most likely reason the first campaign was rejected.

**Do:** I put your real site key into `index.html` and add `_config.yml`, so the `automation/` and `scripts/` folders aren't published. You then merge and push:
```powershell
git checkout main
```
```powershell
git merge --ff-only claude/hvac-plumbing-lead-automation-7f8782
```
```powershell
git push origin main
```
The form still sends to your old Make scenario until step 6.1. Old leads keep working, and the extra fields are ignored.

**Done when:** www.firstminutereply.com shows the consent checkbox and the "I'm human" check on the contact form.
**Verify:** I load the live page and confirm both, and you submit the form once yourself to confirm it still shows the thank-you message.

### 0.6 Resubmit the A2P texting campaign
**Do:** in Twilio Console → Messaging → Regulatory compliance → Campaigns, edit or resubmit the rejected campaign:
- **Use case:** Customer Care.
- **Sample messages:** messages 1–4 from [`templates/sample-messages.txt`](templates/sample-messages.txt).
- **Opt-in:** "Website form with an unticked SMS consent checkbox". Give the URL `https://www.firstminutereply.com/#contact` and paste the consent wording.
- Make sure the opt-out (STOP) and help (HELP) keywords are listed.

**Done when:** the campaign status is **In progress / Pending review**, not Rejected.
**Verify:** screenshot of the campaign status. Record the resubmission fee in the tracker's Expenses sheet.

---

## Phase 1: Lock down the accounts

### 1.1 Create a Twilio API key
**Do:** Twilio Console → Account → API keys & tokens → **Create API key** (Standard), named `LeadLock Make`. Save the **SID** (`SK…`) and **secret** in your password manager; the secret is shown only once. Also copy your **Account SID** (`AC…`).
**Done when:** the key is listed in Twilio.
**Verify:**
```powershell
$env:TWILIO_ACCOUNT_SID="AC..."; $env:TWILIO_API_KEY="SK..."; $env:TWILIO_API_SECRET="(paste)"
python scripts/leadlock_verify.py twilio
```
This prints `PASS` with your phone numbers listed. It reads data only; nothing is sent.

### 1.2 Limit Twilio to the US and Canada
**Do:**
- Twilio Console → Messaging → Settings → **Geo permissions**: tick **United States** and **Canada** only.
- Do the same under Voice → Settings → **Geo permissions**.

**Done when:** both pages show only the US and Canada allowed.
**Verify:** screenshot of each page.

### 1.3 Twilio spending alert
**Do:** Twilio Console → Billing → **Usage triggers**: add a trigger for "Total price, daily, $20" that emails you.
**Done when:** the trigger is listed.
**Verify:** screenshot.

### 1.4 Anthropic spending limit and new key
**Do:** Anthropic Console → Settings → Limits: set a monthly spend limit (e.g. $25). Make sure there is credit on the account.
**Done when:** the limit shows, and the new key works.
**Verify:**
```powershell
$env:ANTHROPIC_API_KEY="(paste new key)"
python scripts/leadlock_verify.py anthropic
```
It must print `PASS`. It sends one tiny request, under $0.01.

### 1.5 SendGrid domain and sender
**Do:**
1. SendGrid → Settings → Sender Authentication → **Authenticate your domain** for `firstminutereply.com`.
2. Add the DNS records it shows at Namecheap.
3. Wait for SendGrid to mark them **Verified**.

**Done when:** SendGrid shows the domain as Verified.
**Verify:**
```powershell
$env:SENDGRID_KEY="(paste)"; $env:FMR_TEST_EMAIL="you@gmail.com"
python scripts/leadlock_verify.py sendgrid --from hello@firstminutereply.com
```
The test email must land in your **inbox**, not spam. Use any address at the verified domain as `--from`.

### 1.6 Make paid plan, team and notifications
**Do:**
- Make → Subscription: be on **Core** or higher. The free plan runs only 2 active scenarios, and LeadLock has 10.
- Team: only you are Admin.
- Profile → Notifications: turn on emails for errors and for warnings about deactivated scenarios.

**Done when:** all three are set.
**Verify:** screenshot of the Subscription page. Log the plan's price and start date in the tracker.

---

## Phase 2: Data

### 2.1 Airtable base and tables
**Do:** create the base `LeadLock` with the `Clients`, `Leads` and `Errors` tables, exactly as in [airtable-schema.md](airtable-schema.md). Field names and types must match exactly.
**Done when:** the schema check passes.
**Verify:**
```powershell
$env:AIRTABLE_TOKEN="(paste)"; $env:AIRTABLE_BASE_ID="app..."
python scripts/leadlock_verify.py airtable
```
It must print `PASS` for every table. Anything missing or misspelled is listed by name.

### 2.2 Clients rows
**Do:** add two rows to `Clients`.

`firstminutereply` (your own business):
- `active` and `followup_enabled` ticked
- `twilio_from` = `+17193012546`
- your phone in `owner_phone`
- `form_hosts` = `firstminutereply.com,www.firstminutereply.com,example.com`. Remove `example.com` at step 6.1; Cloudflare's test keys report it.
- `daily_cap` = 50
- `alert_if_quiet_days` = 7
- `weekly_report` ticked
- `timezone` = `America/Denver`
- `from_email` at the domain verified in 1.5

`leadlock-health` (for the daily health check):
- `business_name` = `LeadLock Health`
- `active` ticked
- `from_email` as above
- `owner_phone` **blank**; `followup_enabled`, `urgent_call` and `weekly_report` **unticked**

**Done when:** the row check passes.
**Verify:** run `python scripts/leadlock_verify.py airtable` again. It also checks both rows and prints the health row's record id (`rec…`), which you need in 2.3.

### 2.3 Make data store `fmr_config`
**Do:** Make → Data stores → **Add data store** named `fmr_config`. Create a data structure with the text fields below, then add one record with key `main`.

| Field | Value |
|---|---|
| `anthropic_key` | from 1.4 |
| `twilio_sid` | Account SID `AC…` (1.1) |
| `twilio_api_key` / `twilio_api_secret` | `SK…` and its secret (1.1). Never the main Auth Token |
| `sendgrid_key` | from 0.1 |
| `airtable_token` / `airtable_base_id` | from 0.1 / 2.1 |
| `turnstile_secret` | Cloudflare's **test** secret `1x0000000000000000000000000000000AA` for now; switched to the real one at 6.1 |
| `internal_key` | run `python -c "import secrets;print(secrets.token_urlsafe(32))"` |
| `twilio_inbound_token` | run the same command again for a second value |
| `owner_phone` / `owner_email` | where system alerts go (you) |
| `alert_from_number` / `alert_from_email` | `+17193012546` and an address at the verified domain |
| `health_client_record_id` | the `rec…` id from 2.2 |
| `health_email` | e.g. `you+leadlock-health@gmail.com` |
| `process_lead_url`, `error_alert_url`, `missed_call_url` | leave blank; filled in at 3.2, 3.1 and 4.3 |
| `lead_retention_days` / `error_retention_days` | leave blank for the defaults (548 / 90) |

**Done when:** the record `main` exists with every value except the three URLs.
**Verify:** go down the table above one row at a time, and compare each field name and value with the record in Make. Field names must match exactly, including lowercase and underscores. In the step's Notes cell, list each field you checked. Steps 3.1 and 3.2 will then prove the keys actually work, and if they fail, come back here first.

### 2.4 Gate: texting campaign approved
**Do:** wait for Twilio's decision on the campaign from 0.6. If it's rejected again, read the reason, fix it, resubmit, and repeat.
**Done when:** Twilio shows the campaign as **Verified / Approved**, and `+17193012546` is attached to it.
**Verify:** screenshot. Until this passes, every check from Phase 3 on fails at the texting step (Twilio error 30034), so don't start Phase 3 yet.

---

## Phase 3: Core scenarios, one at a time

How to import any scenario:
1. Make → **Create a new scenario** → **⋯** → **Import Blueprint**, and pick the file from [`blueprints/`](blueprints).
2. If it starts with a webhook: click the first module, choose **Add**, name it `LeadLock S#`, and copy the URL.
3. In every **Load fmr_config** module, select the `fmr_config` data store.
4. Scenario settings (gear icon): **Allow storing of incomplete executions** ON, **Number of consecutive errors** 10.
5. Save. Don't turn on scheduling until that step's Verify says to.

If a module shows empty settings after import, compare it with the same module in the blueprint JSON. Every value is there.

### 3.1 S6 Error Alert
**Do:**
1. Import `S6-error-alert.json` and copy its webhook URL into `fmr_config.error_alert_url`.
2. Teach the webhook its fields: choose **Re-determine data structure** on the webhook module, then run `python scripts/leadlock_verify.py sample <S6 url> --shape s6`.
3. Turn the scenario ON.

**Done when:** a test alert texts you, emails you and logs an Errors row.
**Verify:**
```powershell
$env:FMR_S6_URL="<S6 url>"; $env:FMR_INTERNAL_KEY="(internal_key)"
python scripts/leadlock_verify.py s6
```
It also needs `$env:AIRTABLE_TOKEN` and `$env:AIRTABLE_BASE_ID` from 2.1. If you opened a new PowerShell window, set them again. It must print `PASS: Errors row found`, and the text and email must arrive.

### 3.2 S3 Process Lead
**Do:**
1. Import `S3-process-lead.json` and copy its URL into `fmr_config.process_lead_url`.
2. Teach the webhook its fields: run `python scripts/leadlock_verify.py sample <S3 url> --shape s3`.
3. Turn the scenario ON.

**Done when:** a lead sent straight to S3 gets an AI-written text and email, the contractor alert arrives, and a `Contacted` row is logged with `ai_used = true`.
**Verify:**
```powershell
$env:FMR_S3_URL="<S3 url>"; $env:FMR_CLIENT_RECORD_ID="(rec id of the firstminutereply row)"; $env:FMR_TEST_PHONE="+1..."; $env:FMR_TEST_EMAIL="you@gmail.com"
python scripts/leadlock_verify.py s3
```
It must print `PASS` with the reply time in seconds. The text, email and contractor alert must all arrive.

### 3.3 S1 Website Intake
**Do:**
1. Import `S1-web-intake.json`.
2. Teach the webhook its fields: run `python scripts/leadlock_test.py --sample <S1 url>`.
3. Turn the scenario ON.

**Done when:** all 9 website test cases pass.
**Verify:**
```powershell
$env:FMR_S1_URL="<S1 url>"; $env:FMR_CLIENT_ID="firstminutereply"
python scripts/leadlock_test.py --only valid honeypot no-token bad-client no-consent bad-phone injection dup dup-again
```
It must print `9/9 passed`.

### 3.4 S2 Facebook Intake
**Do:**
1. Import `S2-facebook-intake.json`.
2. Teach the webhook its fields: run `python scripts/leadlock_test.py --sample <S2 url> --sample-fb`.
3. Turn the scenario ON.

**Done when:** the Facebook test case passes.
**Verify:** set `$env:FMR_S2_URL`, then run `python scripts/leadlock_test.py --only facebook`. It must print `1/1 passed`.

---

## Phase 4: Two-way texting and calls

**You need a second phone for this phase.** S5 treats any text from `owner_phone` as a contractor command. During testing, set `owner_phone` on the `firstminutereply` Clients row to a second phone (a family member's works), and use your own phone as the lead.

### 4.1 S5 Replies
**Do:**
1. Import `S5-sms-replies.json`.
2. In Twilio → Phone numbers → `+17193012546` → Messaging → **A message comes in**, set: Webhook `<S5 URL>?token=<twilio_inbound_token>`, HTTP POST.
3. Teach the webhook its fields: send one text to the Twilio number.
4. Turn the scenario ON.

**Done when:** replying `yes` from your phone (the lead) marks the lead `Replied` and forwards the text to the second phone.
**Verify:** run `python scripts/leadlock_test.py --only valid`, then reply `yes` to the text you get. Then:
```powershell
python scripts/leadlock_verify.py lead --email you+ll-valid-XXXX@gmail.com
```
It must show `status: Replied`. Use the email address printed by the test run.

### 4.2 Contractor reply codes
**Do:** nothing new to import; S5 handles these.
**Done when:**
- From the second phone, `1` marks the newest open lead `Booked` and gets a confirmation.
- `hello` gets the code instructions.

**Verify:** run `python scripts/leadlock_verify.py lead --email ...` again. It must show `status: Booked` and `contractor_note: Booked`.

### 4.3 S7 Missed-Call Text-Back
**Do:**
1. Import `S7-missed-call.json` and copy its URL into `fmr_config.missed_call_url`.
2. In Twilio, on the same number → Voice → **A call comes in**, set: Webhook `<S7 URL>?token=<twilio_inbound_token>`, HTTP POST.
3. Turn the scenario ON.

**Done when:** calling the Twilio number rings the second phone. If nobody answers it:
- your phone gets the text-back
- the second phone gets a MISSED CALL alert
- a `missed_call` lead is logged

A second call the same day sends no second text.
**Verify:** run `python scripts/leadlock_verify.py lead --phone +1<your number> --source missed_call`. It must show exactly 1 row.

---

## Phase 5: Scheduled automations

### 5.1 S4 24h Follow-up
**Do:** import `S4-followup-24h.json` and leave scheduling OFF for now.
**Done when:** one test lead gets exactly one follow-up.
**Verify:**
1. In Airtable, on a `Contacted` test lead, set `followup_enabled` = `true` and `follow_up_count` = 0.
2. In S4's "Leads due for follow-up" module, change `>=24` to `>=0` and save.
3. Click **Run once**. One follow-up text and email arrive, and the lead turns `Followed Up`.
4. Click **Run once** again. Nothing is sent.
5. Change `>=0` back to `>=24`, save, and set scheduling to every 60 minutes, ON.

### 5.2 S8 Weekly Report
**Do:** import `S8-weekly-report.json`.
**Done when:** a report text and email arrive, with counts that match Airtable.
**Verify:** click **Run once**. Compare the lead count in the report with the leads on the Airtable `Leads` table created in the last 7 days. Then set the schedule to Mondays at 8:00, ON.

### 5.3 S10 Data Retention
**Do:** import `S10-data-retention.json`.
**Done when:** a run finishes without errors and deletes nothing, because all data is new.
**Verify:** **Run once**, then check that the execution history shows success and the Leads count is unchanged. Then set the schedule to daily at 3:00, ON.

### 5.4 S11 Daily Health Check
**Do:** import `S11-health-check.json`.
**Done when:** the daily email says "test lead passed", and the test lead is gone from Airtable again.
**Verify:** **Run once**, then check your inbox and Airtable. Then set the schedule to daily at 8:00, ON.

---

## Phase 6: Go live

### 6.1 Point the website at the new system
**Do:**
1. Send me the S1 URL. I'll put it in `script.js` and commit; you push to `main` as in 0.5.
2. In `fmr_config`, set `turnstile_secret` to the **real** secret from 0.4.
3. Remove `example.com` from every `form_hosts`.

**Done when:** a real submission on www.firstminutereply.com from your own phone gets the text and email within 60 seconds and is logged.
**Verify:** submit the live form, then run `python scripts/leadlock_verify.py lead --email <what you entered>`. It must show `Contacted` with `response_seconds` under 60.

### 6.2 Delete the old Make scenario
**Do:** in Make, delete the old scenario whose webhook is `hook.us2.make.com/v81x9…`. Its URL is public in the site's git history.
**Done when:** the old URL no longer accepts data.
**Verify:**
```powershell
python scripts/leadlock_verify.py old-webhook
```
It must print `PASS: old webhook is gone`. Mark the Subscriptions row Done.

### 6.3 Final settings
**Do:**
- Turn on **Data is confidential** in every scenario's settings.
- Set `owner_phone` on your Clients row back to your own phone.

**Done when:** all 10 scenarios are ON and show the confidential setting.
**Verify:** screenshot of the Make scenarios list.

### 6.4 One clean week
**Done when:** 7 daily S11 emails in a row show "test lead passed" with no unexplained errors.
**Verify:** count the emails. **LeadLock is now live, secure and fully automated.**

---

## Phase 7: Add a contractor (repeat for each client)

Do these steps only after Phase 6 is complete, with the same rule: one at a time, each verified before the next.

1. **Number and campaign.** Buy or port a local Twilio number for them and attach it to an approved A2P campaign under their business.
   *Verify:* Twilio shows the number on an approved campaign.
2. **Clients row.** Add their row: Twilio number, `from_email` (domain authenticated in SendGrid as in 1.5), time zone, toggles, `form_hosts`, `daily_cap`, `alert_if_quiet_days`, `forward_phone`, `weekly_report` and `avg_job_value`.
   *Verify:* `python scripts/leadlock_verify.py airtable --client <their client_id>` prints PASS.
3. **Twilio webhooks.** Point their number's message webhook at S5 and its call webhook at S7 (as in 4.1 and 4.3).
   *Verify:* a missed-call test as in 4.3.
4. **Form.** Add their domain to the Turnstile widget (past 10 hostnames, give them their own widget and put its secret in their `turnstile_secret`). Install [`embed/contractor-form.html`](embed/contractor-form.html) on their site with their `client_id`.
   *Verify:* a live submission as in 6.1.
5. **Facebook (if they run lead ads).**
   1. Clone S2, replace module 1 with **Facebook Lead Ads → Watch Leads**, and connect their page and form.
   2. In module 3 "Clean input", remap the fields and set `client_id` to theirs. Set `consent` to `true` only if the Meta form has an SMS consent checkbox.
   3. In module 4's filter, delete the `1.auth` condition.

   *Verify:* Meta's **Lead Ads Testing Tool** lead appears with `source: facebook_ad`.
6. **Tell them how it works:** the reply codes (`1` booked, `2` no answer, `3` not a fit), and that the Twilio number is their business line for missed-call text-back.
