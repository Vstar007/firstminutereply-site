# LeadLock setup

Allow about 2–3 hours, plus the wait for Twilio's carrier registration. You enter every key yourself, in Make. Keys never go into this repo or the website.

## 0. Before you start: secure your keys

Your `AI-Business` folder has API keys saved as plain `.txt` files (Claude, SendGrid, Airtable, "LeadLock"), and OneDrive syncs them to the cloud.

1. Create **new** keys in each service (Anthropic Console, SendGrid, Airtable, and Twilio if one of those files holds a Twilio key).
2. Revoke the old keys.
3. Store the new keys in a password manager and delete the `.txt` files.

The new keys go into Make in step 3 below.

## 0b. Review existing subscriptions before you buy anything

Open `AI-Business\LeadLock_Cost_Tracker.xlsx` and go to its **Subscriptions** sheet. It lists every service you've already signed up for. Work through each row: set Keep, Cancel or Update, fill in the renewal or trial-end date, and mark Done. The rows that matter most for LeadLock:

| Service | Action |
|---|---|
| Twilio A2P campaign | **Rejected, so resubmit.** Use the new consent checkbox wording and [`templates/sample-messages.txt`](templates/sample-messages.txt). No real texts go out until it's approved |
| Twilio number (719) 301-2546 | **Keep.** Reuse it as FirstMinuteReply's `twilio_from` (step 6) instead of buying a new one |
| Make.com Core trial | **Update.** Fill in the trial end date and start paying ($29/mo) only when you're ready to go live |
| Namecheap Private Email | **Check.** The trial converted on 2026-08-17; keep or cancel it |
| Claude, SendGrid and Airtable keys | **Update.** Replace them (step 0) |
| Old Make scenario (webhook `v81x9…`) | **Cancel.** Delete it after the new S1 is live (step 10) |

Log every new charge in the tracker's Expenses sheet the same day you pay it, and planned LeadLock costs in its **LeadLock build** sheet.

## 1. Accounts

| Service | What you need | Notes |
|---|---|---|
| Make.com | Core plan or higher | 10k ops/mo is enough for about 250 leads/month |
| Anthropic | API key with credit | console.anthropic.com → API Keys |
| Twilio | Account SID + Auth Token, one local number per contractor (or one shared to start) | Trial accounts can only text numbers you've verified |
| Twilio A2P 10DLC | Brand + campaign registration | **Required for US texting. Takes days to weeks; start now.** Campaign use case: "Customer Care". Sample messages and opt-in wording: [`templates/sample-messages.txt`](templates/sample-messages.txt). Opt-in: "website form checkbox" and paste your consent text |
| SendGrid | API key with Mail Send permission, verified sender or domain | Authenticate each `from_email` domain (SPF/DKIM) or mail lands in spam |
| Airtable | Personal access token with `data.records:read` and `data.records:write`, limited to the LeadLock base | |
| Cloudflare Turnstile | One widget listing every form hostname (firstminutereply.com + contractor domains) | Free plan allows 10 hostnames per widget |

## 2. Airtable base

Create a base named `LeadLock` with the three tables in [airtable-schema.md](airtable-schema.md). Field names must match exactly.

Add your first `Clients` row:
- `client_id`: `firstminutereply`
- your business details
- `active`, `followup_enabled` and (optionally) `urgent_call` ticked

Copy the base id (`app…`) from the URL.

## 3. Make data store `fmr_config`

In Make, open **Data stores**, choose **Add data store** and name it `fmr_config`. Create a data structure with these text fields, then add one record with key `main`:

| Field | Value |
|---|---|
| `anthropic_key` | Anthropic API key |
| `twilio_sid` / `twilio_token` | Twilio Account SID / Auth Token |
| `sendgrid_key` | SendGrid API key |
| `airtable_token` / `airtable_base_id` | Airtable token / `app…` id |
| `turnstile_secret` | Turnstile secret key. For testing, use Cloudflare's test secret `1x0000000000000000000000000000000AA` |
| `internal_key` | A long random string, e.g. the output of `python -c "import secrets;print(secrets.token_urlsafe(32))"` |
| `twilio_inbound_token` | Another long random string |
| `process_lead_url` | S3 webhook URL (fill in at step 4) |
| `error_alert_url` | S6 webhook URL (fill in at step 4) |
| `owner_phone` / `owner_email` | Where system error alerts go (you) |
| `alert_from_number` / `alert_from_email` | Twilio number and verified SendGrid sender for alerts |

## 4. Import the scenarios

Import each file from [`blueprints/`](blueprints) in this order: **S6 → S3 → S1 → S2 → S5 → S4**. In Make, choose **Create a new scenario**, open the **⋯** menu and choose **Import Blueprint**.

After each import:

1. **Webhook trigger (S1, S2, S3, S5, S6).** Click the module, choose **Add**, and name the webhook (e.g. `LeadLock S3`). Copy the URL.
2. **Learn the data structure.** In the webhook module choose **Re-determine data structure**, then send one sample:

   ```powershell
   python scripts/leadlock_test.py --sample <webhook-url>
   ```

   - S2: add `--sample-fb`.
   - S3 and S6: send any small JSON containing the fields the scenario reads, or run S1 once later; the structure fills in on first use.
   - S5: text the Twilio number once after step 6.
3. **Data store module ("Load fmr_config").** Select the `fmr_config` data store.
4. **Save the scenario** and turn scheduling **ON**. Webhook scenarios should run "Immediately"; S4 runs every 60 minutes.

As you go, put the S6 URL into `fmr_config.error_alert_url` and the S3 URL into `fmr_config.process_lead_url`.

If a module shows empty settings after import, open it and compare with the same module in the blueprint JSON. The HTTP modules are standard **HTTP → Make a request** modules; every value is in the JSON.

## 5. Website

- **firstminutereply.com.** In `script.js`, set `WEBHOOK_URL` to the S1 webhook URL. In `index.html`, replace the Turnstile test site key `1x00000000000000000000AA` with your real site key. Then delete the old Make scenario behind the previous webhook URL; that URL is public in git history.
- **Contractor sites.** Copy [`embed/contractor-form.html`](embed/contractor-form.html), set the three CONFIG values and the business name, and paste it into their site. Add their hostname to the Turnstile widget.

## 6. Twilio incoming messages (S5)

For each Twilio number, under **Phone Numbers → Active numbers → (number) → Messaging**, set **A message comes in** to:

```
Webhook  <S5 webhook URL>?token=<twilio_inbound_token>   HTTP POST
```

Leave Twilio's Advanced Opt-Out on, so STOP, HELP and START are handled by Twilio as well.

## 7. Facebook Lead Ads (S2)

S2 ships with a test webhook so it can be tested without Meta. To go live for a contractor:

1. Clone S2 (one copy per Facebook page).
2. Replace module 1 with **Facebook Lead Ads → Watch Leads**, and connect the page and lead form.
3. In module 3 "Clean input", remap the six inputs to the lead's form fields: client id, name, phone, email, zip, service/question and details. Set `client_id` to the contractor's id as plain text. Set `consent` to `true` only if the Meta form has a custom disclaimer with an SMS consent checkbox, and put its wording in `consent_text`.
4. In module 4's filter, delete the `1.auth` condition. The Facebook trigger is already authenticated.
5. Test with Meta's **Lead Ads Testing Tool**.

## 8. Add a new contractor (repeat per client)

1. Add a `Clients` row with their Twilio number, sender email (domain authenticated in SendGrid), time zone and toggles.
2. Point their Twilio number's incoming webhook at S5 (step 6).
3. Install the form snippet (step 5) and/or clone S2 for their Facebook page (step 7).
4. Run the tests in step 9 with `FMR_CLIENT_ID` set to their `client_id`.

## 9. Test end to end

Use the Turnstile **test** secret in `fmr_config` while testing, then switch to the real one.

```powershell
$env:FMR_S1_URL="<S1 url>"; $env:FMR_S2_URL="<S2 url>"; $env:FMR_INTERNAL_KEY="<internal_key>"
$env:FMR_CLIENT_ID="firstminutereply"; $env:FMR_TEST_PHONE="+1XXXXXXXXXX"; $env:FMR_TEST_EMAIL="you@gmail.com"
$env:AIRTABLE_TOKEN="<token>"; $env:AIRTABLE_BASE_ID="app..."
python scripts/leadlock_test.py
```

The script sends ten cases: valid, honeypot, missing bot token, unknown client, no consent, bad phone, prompt injection, a duplicate pair and a Facebook lead. It then checks Airtable and prints PASS/FAIL for each.

Then check these by hand:
- **Texts.** The valid, injection, duplicate and Facebook cases text your phone; the duplicate pair sends only once.
- **Emails** arrive in your inbox.
- **Contractor alert** reaches `owner_phone`.
- **Reply.** Answer "yes" to one text: the lead turns `Replied` and the reply is forwarded.
- **AI failure.** Temporarily change `anthropic_key` to `bad`, run `--only valid`, and confirm the template text arrived and S6 alerted you. Restore the key.
- **Follow-up.**
  1. In Airtable, temporarily change one test lead's `followup_enabled` to `true` and `status` to `Contacted`.
  2. In S4's search module, temporarily change `>=24` to `>=0`.
  3. Run S4 once: one follow-up arrives and the status changes to `Followed Up`.
  4. Run S4 again: nothing is sent.
  5. Change the search back to `>=24`.

## 10. Go live

- Switch `turnstile_secret` and the site key to the real Turnstile keys.
- A2P 10DLC campaign approved (texts to unverified numbers fail until then).
- In each scenario's settings, turn on **Data is confidential**. Lead details then stop appearing in execution logs.
- Turn on Make's email notifications for scenario errors (profile → Notifications).
