# LeadLock setup

**How this guide works.** The setup is split into 7 phases (0–6) and 31 steps, plus Phase 7, which you repeat for each new contractor. Do them in order, one at a time.

- Every step ends with **Done when**, which is how you know it's finished.
- **Verify** says how to check it: a command, or what to look for on screen.
- Don't start a step until the one before it is verified.
- Track progress on the **Setup progress** sheet in `AI-Business\LeadLock_Cost_Tracker.xlsx`. Each row stays Locked until the row above it is Verified.

**Ground rules.**
- You enter every key yourself, in each service's own website or in Make. Keys never go into this repo, the website, chat or a `.txt` file. Each key lives in Bitwarden, Make's `fmr_config` and Windows Credential Manager, as described in "Key storage, security and rotation" below.
- Verification commands read keys from Windows Credential Manager, saved with `scripts/leadlock_secrets.py`. You can also set them for one PowerShell window with `$env:NAME="..."`.

**Time.** Roughly 1–2 hours per phase. There is also one wait you can't speed up: Twilio's approval of the texting campaign (A2P 10DLC), which takes days to weeks. Phase 0 starts that clock, and Phases 1–2 fill the wait.

Commands assume a PowerShell window in the folder that holds this repo's `scripts/` folder. Until this branch is merged into `main`, that is `FirstminuteReply\.claude\worktrees\hvac-plumbing-lead-automation-7f8782`; after the merge, it's `FirstminuteReply` itself. Two helper scripts live in `scripts/`:
- `leadlock_verify.py` runs the checks in this guide.
- `leadlock_test.py` runs the end-to-end lead tests.

---

## Key storage, security and rotation (read before Phase 0)

### Where each key lives
LeadLock runs in Make's cloud, so it can't read anything stored on your PC. That's why each key is kept in three places, each with one job.

| Job | Where | Protected by | Cost |
|---|---|---|---|
| Master copy of every key: backup, and recovery if the laptop is lost | **Bitwarden** (free plan) | Encryption, your master password, two-factor login | $0 |
| What the live system uses | **Make data store `fmr_config`** | Make's encryption, your Make login with two-factor; you're the only member | $0, included in your Make plan |
| What the check scripts on this PC use | **Windows Credential Manager**, through `scripts/leadlock_secrets.py` | Windows encryption, tied to your Windows login | $0, built into Windows |

**Make access rule:** the data store shows its values to anyone in your Make organization. It's acceptable only while you are the only member. Before you add anyone, switch the keys to Make Keychain connections. Ask Claude to update the blueprints when that day comes.

### Options considered

| Option | Cost | Why or why not |
|---|---|---|
| Permanent environment variable (`setx`) | $0 | **No.** Plain text in the Windows registry, readable by any program you run, and it leaks into child programs and crash logs |
| Environment variable for one window (`$env:X="..."`) | $0 | Fine for a one-off check. It's gone when the window closes, but you paste every time |
| Config file in your user profile (e.g. `C:\Users\Animv\.leadlock\config.json`) | $0 | **No.** Plain text on disk, the same problem as the old `.txt` files: easy to sync, back up, copy or commit by mistake |
| **Windows Credential Manager** (via `keyring`) | $0 | **Chosen for the PC.** Encrypted, readable only by your Windows account, read automatically by the scripts |
| Bitwarden command-line tool | $0 | Good, but asks for the master password every session |
| **Bitwarden** (free) | $0 | **Chosen as the master copy** |
| Bitwarden Premium / 1Password / Proton Pass | ~$10 / ~$36 a year / free–paid | Equally safe; not needed |
| KeePassXC | $0 | One encrypted file; you manage its backups |
| **Make data store** | $0 | **Chosen for the live system**, under the access rule above |
| Make Keychain | $0 | Hides values even from you, but adds about 25 setup clicks, and every rotation updates each connection. Switch to it if your Make team grows |
| Make custom variables | Higher Make plan | No security gain over the data store |
| Cloud secrets services (AWS, Azure, Doppler) | ~$0–5/month | Make would need another key to reach them. Overkill for one person |

### What this costs your automation system
- **Money:** $0 a month added.
- **Make operations:** each scenario run uses 1 operation to read `fmr_config`, about 750 of your 10,000 operations a month. That's already in the cost tracker's estimates.
- **Your time:** about 20–30 minutes every 90 days to rotate the keys.

### Security rules
1. **Least privilege.** Each key gets only what LeadLock needs:
   - Resend: Sending access only, for `firstminutereply.com` only
   - Airtable: 3 scopes, on the LeadLock base only
   - Twilio: an API key, never the main Auth Token
2. **One named key per purpose** (`LeadLock Make`), so it can be revoked without breaking anything else.
3. **Keys never go** in a file, email, chat, spreadsheet, screenshot or this repo. Never paste one to Claude.
4. **Hidden entry.** `leadlock_secrets.py set` hides what you paste, so keys never appear on screen or in PowerShell history.
5. **Two-factor login** on Bitwarden, Make, Windows, and every service account.
6. **Leak response.** If a key might have leaked, rotate it now (below). Don't wait for the 90 days.

### Rotating a key (every 90 days, or immediately after a suspected leak)
Do the steps in order. Each one has a check.

| # | Do | Check |
|---|---|---|
| 1 | Create a new key in the service, named `LeadLock Make`, with the same limited permissions | It's listed in the service |
| 2 | Save it in Bitwarden. Note the date in the entry | Bitwarden entry updated |
| 3 | Update the matching field in Make → Data stores → `fmr_config` → `main` | Field shows the new value |
| 4 | `python scripts/leadlock_secrets.py set <name>` | Prints `PASS: saved` |
| 5 | `python scripts/leadlock_verify.py new-keys`. After Phase 3, also run `leadlock_verify.py s6` | `PASS` (and the S6 test alert arrives) |
| 6 | Revoke the **old** key in the service | Only the new key is listed |
| 7 | `python scripts/leadlock_verify.py retired --service <name>`, pasting the old key (hidden; not saved) | `PASS: the old key is rejected` |
| 8 | `python scripts/leadlock_secrets.py rotated <name>`, then update **Last rotated** in the tracker's **Key rotation** sheet | Sheet shows OK |

To see what's due at any time, run `python scripts/leadlock_secrets.py status`. The Key rotation sheet shows the same.

---

## Phase 0: Clean up and start the approval clock

Nothing gets built in this phase. It removes the exposed keys, protects the accounts, and gets the texting campaign approval moving.

### 0.1 Replace the exposed API keys
Four keys sit in plain-text files in `AI-Business`. A check on 2026-11-25 found:
- `ClaudeAPIKey.txt` is already dead.
- `Leadlock-Real API.txt` is a **live Anthropic key**.
- `AIrtable-Token.txt` and `Sengrid API Key.txt` are **live**.

Do the parts in order. Each has its own check, and you don't start the next part until it passes. Where each key goes is explained in "Key storage, security and rotation" above.

**Part A: set up the two safe places**
1. Install **Bitwarden** (free) on your computer and phone.
2. Create the account with a long master password, a 4–5 word phrase used nowhere else.
3. Turn on two-step login: Bitwarden → Settings → Security → Two-step login → authenticator app.
4. Print the recovery code and keep it on paper, away from the computer.
5. Install the helper's one dependency:
   ```powershell
   python -m pip install --user keyring
   ```

> **Check A:**
> - Locking Bitwarden and unlocking it asks for the master password and a two-factor code.
> - The recovery code is stored on paper.
> - `python scripts/leadlock_secrets.py list` prints a table of key names, all showing `no` under "saved". Not an error.

**Part B: new Anthropic key**
1. console.anthropic.com → **API Keys** → **Create Key**, named `LeadLock Make`.
2. Copy it into a new Bitwarden entry, "Anthropic - LeadLock Make".
3. Run `python scripts/leadlock_secrets.py set anthropic` and paste it twice. Nothing shows while you paste.
4. Delete **every other** key in the Anthropic list, including the one from `Leadlock-Real API.txt`.

> **Check B:** Anthropic's list shows only `LeadLock Make`, and `set` printed `PASS: saved`.

**Part C: new SendGrid key**
*(Done 2026-11-25. SendGrid's free trial had ended, so on 2026-11-26 email moved to Resend at step 1.5, and the SendGrid key is deleted there. Keep this part as a record.)*
1. app.sendgrid.com → Settings → **API Keys** → **Create API Key**, named `LeadLock Make`.
2. Choose **Restricted Access**, and set only **Mail Send → Full Access**.
3. Copy the key into Bitwarden; SendGrid shows it only once.
4. Run `python scripts/leadlock_secrets.py set sendgrid`.
5. Delete the old key.

> **Check C:** SendGrid's list shows only `LeadLock Make`, and `set` printed `PASS: saved`.

**Part D: new Airtable token**
1. Create a base named `LeadLock` if you don't have one; empty is fine.
2. Airtable → avatar → **Builder hub** → **Personal access tokens** → **Create token**, named `LeadLock Make`:
   - **Scopes:** `data.records:read`, `data.records:write`, `schema.bases:read`
   - **Access:** only the `LeadLock` base
3. Copy the token into Bitwarden.
4. Run `python scripts/leadlock_secrets.py set airtable`.
5. Delete the old token.

> **Check D:** Airtable's list shows only `LeadLock Make`, and `set` printed `PASS: saved`.

**Part E: prove the swap worked (before deleting any files)**
Run these two checks. Both read the keys themselves; you paste nothing.
```powershell
python scripts/leadlock_verify.py new-keys
```
```powershell
python scripts/leadlock_verify.py old-keys
```
- `new-keys` reads the new keys from Credential Manager and checks that each works with only the permissions it should have.
- `old-keys` reads the old keys from the `.txt` files and checks that every service now rejects them. It prints no keys and changes nothing.

> **Check E:**
> - `new-keys` prints `PASS: the new keys work with the right permissions`. (Since 1.5 it checks Resend instead of SendGrid.)
> - `old-keys` prints `PASS: every old key is rejected`.
> - If either prints FAIL, fix that part first.

**Part F: delete the files and record the dates**
1. Delete `ClaudeAPIKey.txt`, `Leadlock-Real API.txt`, `AIrtable-Token.txt` and `Sengrid API Key.txt`. Keep `All with AI.txt`; it holds no keys.
2. Empty the Windows Recycle Bin.
3. At onedrive.live.com → **Recycle bin**, delete the four files there too. OneDrive keeps deleted files for 30 days.
4. In the tracker's **Key rotation** sheet, enter today's date as **Created** and **Last rotated** for Anthropic, SendGrid and Airtable.

> **Check F:**
> - `python scripts/leadlock_verify.py keys-gone` prints `PASS: no plain-text key files found`.
> - The files appear in neither recycle bin.
> - `python scripts/leadlock_secrets.py status --step 0.1` prints `PASS`.
> - The Key rotation sheet shows OK for those three rows.

**Done when:** checks A–F have all passed.
**Verify:** paste the PASS lines from E and F into the step's Evidence cell on the Setup progress sheet, then set Status to Verified.

### 0.2 Turn on two-factor login everywhere
**Do:** turn on two-factor login (an authenticator app, not SMS, where offered) on all 9 accounts:
- **Namecheap** first: it controls the domain, so the website and the email
- Make, Twilio, Anthropic (through your Google or email login), SendGrid (replaced by Resend at 1.5, which gets two-factor there), Airtable, Cloudflare, Meta and GitHub
- also the email account these logins reset to

Save every set of backup or recovery codes in that account's Bitwarden entry. If a site downloads them as a file, copy them into Bitwarden, then delete the file and empty the Recycle Bin.
**Done when:** each account asks for a code at sign-in, and no recovery-code files are left on the PC.
**Verify:** sign out of each account and back in; it asks for a code. List the accounts in the step's Evidence cell. Claude scans Downloads, Desktop, Documents, AI-Business and the Recycle Bin for recovery-code files, by name only.

### 0.3 Review existing subscriptions
**Do:** in the tracker's **Subscriptions** sheet, give every row an Action (Keep / Cancel / Update) and a renewal or trial-end date. Do the actions that don't depend on later steps:
- Make trial: record the date it converts to paid
- domain renewal dates (turn on Auto-Renew for firstminutereply.com)
- **registered agent:** look up InvolvingLife LLC on sos.state.co.us. The owner is the agent, so it's $0. Also note the periodic report month (July)
- **business email:** the old `hello@involvinglife.com` mailbox was cancelled. The new mailbox is **`support@firstminutereply.com`** on Namecheap Private Email: buy it, create the mailbox (password in Bitwarden), set the domain's Mail Settings to Private Email, and test it both ways. Log the purchase in Expenses

Mark those rows Done = Yes.
**Done when:** the only rows still at Done = No are these three, each finished by a later step:
- Twilio A2P campaign (step 0.6)
- old Make scenario (step 6.2)
- Cloudflare Turnstile (step 0.4)

**Verify:** on the Subscriptions sheet, "Actions still open" shows 3. Claude checks the domain's public mail records (MX and SPF point to Private Email) and that the website records are untouched. You confirm the test email went both ways.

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

**Do:** Claude puts your real site key into `index.html`, replaces every `hello@involvinglife.com` (8 places: home page, Privacy, Terms) with `support@firstminutereply.com`, and adds `_config.yml` so the `automation/` and `scripts/` folders aren't published. You then merge and push, from the main `FirstminuteReply` folder:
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

**Done when:** www.firstminutereply.com shows the consent checkbox and the "I'm human" check on the contact form, and every contact email on the site, Privacy and Terms is `support@firstminutereply.com`.
**Verify:** I load the live page and confirm both, and you submit the form once yourself to confirm it still shows the thank-you message.

### 0.6 Resubmit the A2P texting campaign
**Do:** in Twilio Console → Messaging → Regulatory compliance → Campaigns, edit or resubmit the rejected campaign:
- **Use case:** Customer Care.
- **Sample messages:** messages 1–4 from [`templates/sample-messages.txt`](templates/sample-messages.txt).
- **Opt-in:** "Website form with an unticked SMS consent checkbox". Give the URL `https://www.firstminutereply.com/#contact` and paste the consent wording. The business contact email is `support@firstminutereply.com`.
- Make sure the opt-out (STOP) and help (HELP) keywords are listed.

**Done when:** the campaign status is **In progress / Pending review**, not Rejected.
**Verify:** screenshot of the campaign status. Record the resubmission fee in the tracker's Expenses sheet.

---

## Phase 1: Lock down the accounts

### 1.1 Create a Twilio API key
**Do:** Twilio Console → Account → API keys & tokens → **Create API key** (Standard), named `LeadLock Make`. Save the **SID** (`SK…`) and **secret** in Bitwarden; the secret is shown only once. Also save both, and the Account SID, to Credential Manager with the commands below. Also copy your **Account SID** (`AC…`).
**Done when:** the key is listed in Twilio.
**Verify:**
```powershell
python scripts/leadlock_secrets.py set twilio_account_sid
python scripts/leadlock_secrets.py set twilio_api_key
python scripts/leadlock_secrets.py set twilio_api_secret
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
python scripts/leadlock_verify.py anthropic
```
It must print `PASS`. It sends one tiny request, under $0.01.

### 1.5 Email sending with Resend (domain, key, inbox test)
LeadLock sends email through **Resend**. Its free plan allows 100 emails a day and 3,000 a month, with no time limit. The $20/month Pro plan removes the daily cap; move to it once your contractors need more. SendGrid was dropped on 2026-11-26 because its free trial had ended (error "Maximum credits exceeded").

**Part A: account**
1. Sign up at resend.com, ideally with **Continue with Google** or **GitHub**, so the login that already has two-factor protects it. Otherwise, turn on two-factor under Settings → Account.

> **Check A:** signing out and back in asks for your second factor.

**Part B: domain**
1. Resend → **Domains** → **Add domain**: `firstminutereply.com`, region **US East**.
2. At Namecheap → Domain List → Manage → **Advanced DNS**, add each record Resend shows. These are usually an MX and a TXT record for the host `send`, and a TXT record for the host `resend._domainkey`. Enter only the part before `.firstminutereply.com` as Host.
3. Don't touch the existing MX, SPF and `_dmarc` records, or the website records.
4. Back in Resend, click **Verify DNS records**.

> **Check B:** Resend shows the domain as **Verified**. Claude can also look up the records with a DNS check.

**Part C: key**
1. Resend → **API Keys** → **Create API key**, named `LeadLock Make`, with **Permission: Sending access** and **Domain: firstminutereply.com**.
2. Copy it into Bitwarden, "Resend - LeadLock Make". It's shown only once.
3. Run `python scripts/leadlock_secrets.py set resend`.

> **Check C:** `python scripts/leadlock_verify.py new-keys` prints `PASS Resend key works and is Sending access only`.

**Part D: inbox test**
```powershell
$env:FMR_TEST_EMAIL="you@gmail.com"
python scripts/leadlock_verify.py resend --from support@firstminutereply.com
```
> **Check D:** it prints `PASS`, and the email lands in your Gmail **inbox**, not spam. Gmail → ⋮ → Show original should say SPF, DKIM and DMARC: PASS.

**Part E: retire SendGrid**
1. SendGrid → Settings → API Keys → delete `LeadLock Make`.
2. Run `python scripts/leadlock_verify.py retired --service sendgrid` and paste that key from Bitwarden. It must say it's rejected. Then move the Bitwarden entry to an "Old" folder, or delete it.
3. Run `python scripts/leadlock_secrets.py delete sendgrid`.
4. At Namecheap, delete SendGrid's CNAME records: `em…`, `s1._domainkey` and `s2._domainkey`. **Keep `_dmarc`**, because Resend uses it too.
5. **Don't delete the SendGrid account.** SendGrid now sits under your Twilio account, and its billing page shows the Twilio balance that pays for texts. Deleting it could affect the Twilio account. Left unused, it costs $0.

> **Check E:** `retired` prints PASS, and `leadlock_secrets.py list` no longer shows `sendgrid`. Claude confirms the SendGrid DNS records are gone.

**Done when:** checks A–E pass.
**Verify:** paste the PASS lines into the Evidence cell. In the Key rotation sheet, the `resend` row gets today's date.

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
**Do:** create the `Clients`, `Leads` and `Errors` tables in the LeadLock base, exactly as in [airtable-schema.md](airtable-schema.md). Field names and types must match exactly. A setup script does most of it:
1. Airtable → Builder hub → Personal access tokens → **Create token**, named `LeadLock setup (temporary)`. Give it the scopes `schema.bases:read` and `schema.bases:write`, and access to the LeadLock base only. Don't save it anywhere.
2. Preview, then build. The second command asks for the token, with hidden input:
   ```powershell
   python scripts/leadlock_airtable_setup.py --dry-run
   python scripts/leadlock_airtable_setup.py
   ```
   An old `Leads` table that isn't LeadLock's is renamed to `Leads (old)`, with its records kept. Other tables aren't touched.
3. Add the 3 fields the API can't create, exactly as the script prints them: `Leads.response_seconds` (Formula), and `Leads.created_at` and `Errors.created_at` (Created time).
4. **Delete the temporary token.** The `LeadLock Make` token keeps its 3 scopes.

**Done when:** the schema check passes, and the temporary token is gone.
**Verify:**
```powershell
$env:AIRTABLE_BASE_ID="app..."
python scripts/leadlock_verify.py airtable
```
It must print `PASS` for all three tables. Anything missing or misspelled is listed by name. The Clients-row lines after that are step 2.2; they fail until you add the rows.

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
- `business_name` = `FirstMinuteReply Health`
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
| `resend_key` | from 1.5 (Sending access key) |
| `airtable_token` / `airtable_base_id` | from 0.1 / 2.1 |
| `turnstile_secret` | Cloudflare's **test** secret `1x0000000000000000000000000000000AA` for now; switched to the real one at 6.1 |
| `internal_key` | run `python -c "import secrets;print(secrets.token_urlsafe(32))"`. Save it in Bitwarden too, and later in Credential Manager (step 3.1) |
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
python scripts/leadlock_secrets.py set internal_key
$env:FMR_S6_URL="<S6 url>"
python scripts/leadlock_verify.py s6
```
It also needs `$env:AIRTABLE_BASE_ID` from 2.1; set it again if you opened a new PowerShell window. Keys come from Credential Manager. It must print `PASS: Errors row found`, and the text and email must arrive.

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
5. Change `>=0` back to `>=24`, save, and set scheduling to every 3 hours, ON. (Every 3 hours keeps LeadLock under the Airtable Free plan's 1,000 API calls a month. Once Airtable is on a paid plan, change it to every 60 minutes.)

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
2. **Clients row.** Add their row: Twilio number, `from_email` (its domain added and verified in Resend as in 1.5 Part B; the free plan allows 3 domains in all, so plan on Pro from about the third contractor. Then recreate the Resend key with access to all sending domains, or simply use the contractor's name with your own `firstminutereply.com` address), time zone, toggles, `form_hosts`, `daily_cap`, `alert_if_quiet_days`, `forward_phone`, `weekly_report` and `avg_job_value`.
   *Verify:* `python scripts/leadlock_verify.py airtable --client <their client_id>` prints PASS.
3. **Twilio webhooks.** Point their number's message webhook at S5 and its call webhook at S7 (as in 4.1 and 4.3).
   *Verify:* a missed-call test as in 4.3.
4. **Form.** Add their domain to the Turnstile widget (past 10 hostnames, give them their own widget and put its secret in their `turnstile_secret`). Install [`embed/contractor-form.html`](embed/contractor-form.html) on their site with their `client_id`.
   *Verify:* a live submission as in 6.1.
5. **Facebook (if they run lead ads).**
   1. Their Instant Form needs the SMS consent custom disclaimer with a required checkbox (Consent kit, section 4).
   2. Connect Facebook Lead Ads in Make through a Make credential request; they (or you, as their Page partner) sign in and allow only their Page.
   3. Create a `facebook-lead-ads-new-event` webhook with that connection, Page and form.
   4. Add an `intake(..., fb=True, live={"client_id": ..., "consent_text": ...})` entry in `build_blueprints.py` (copy `S2-fb-firstminutereply.json`), build, then deploy: `python scripts/leadlock_make_deploy.py S2FB --file <json> --hook-id <id> --schedule '{"type":"immediately"}'` and turn it ON.
   5. Facebook connections expire after 60 days: set a reconnect reminder.

   *Verify:* Meta's **Lead Ads Testing Tool** lead appears with `source: facebook_ad`.
6. **Tell them how it works:** the reply codes (`1` booked, `2` no answer, `3` not a fit), the on-call code (`ONCALL 7195550123`, `ONCALL OFF`) if they use business hours, and that the Twilio number is their business line for missed-call text-back.
7. **Go-live gate (required before their first real lead and before billing starts).** Run
   `python scripts/leadlock_watch.py golive --client <their client_id>`. It must print PASS:
   - settings complete;
   - number on the account and routed to S5/S7 with the token;
   - their texting registration (A2P) VERIFIED;
   - Twilio balance at least $20;
   - S4 back to hourly;
   - Make capacity under 90% with them added.

   Then tick its manual checklist: Airtable Team plan, Twilio auto-recharge, Anthropic auto-reload, signed agreement, consent wording on their form, one test lead from their form. Until A2P is approved, run them email-only and don't bill them as live. In that time leads with an email get the email reply, and the contractor gets every new-lead alert by email at `owner_email`.
   Clients never get access to Airtable: they see each lead in their instant alert and get the Monday report.

## Optional per client

### Other trades (roofing, electrical and more)
Fill the four trade profile fields on their Clients row from [templates/trade-profiles.md](templates/trade-profiles.md). The website covers every trade, so nothing changes there.

### Angi and Google Local Services leads (S12)
1. **Google calls:** in their Local Services Ads profile, set the business phone to their LeadLock (Twilio) number. Missed Google calls then get S7's text-back like any other call.
2. **Lead emails:** set `lead_inbox` on their Clients row to the address Angi and Google send lead emails to.
3. In that inbox, add a forwarding address: the S12 Make email address (Make, Webhooks, "LeadLock S12"; never share it). Gmail emails a confirmation code to it. S12 can't match that email to a client, so it emails it to you. Enter the code in their Gmail.
4. Add a filter: from `angi.com`, `homeadvisor.com` or `local-services-noreply@google.com`, forward to the S12 address.
5. Leave `marketplace_sms` unticked unless you've checked the marketplace's terms allow texting its leads. Unticked, the lead gets an email (if Angi gave one) and the contractor gets the instant text and urgent call.
6. Switch S12 on in Make. Test: forward one old Angi lead email from `lead_inbox` yourself, then check the Leads row (source `angi`) and the contractor's text.

### On-call after hours
Set `business_hours` (for example `7-18`) and `oncall_phone`. Outside those hours the new-lead text and urgent call go to the on-call phone.

The owner changes it themselves by texting their LeadLock number from the owner phone (`contractor_phone`). No call to you needed:
- `ONCALL 7195550123` sets the on-call phone. They get a confirmation with their hours.
- `ONCALL OFF` clears it, so every alert goes to the owner again.

Texts from any other phone are treated as lead replies, so only the owner can change it. You can still edit `oncall_phone` in Airtable.
