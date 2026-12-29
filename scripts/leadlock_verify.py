"""Verification checks for the gated LeadLock setup (automation/leadlock/SETUP.md).

Each check prints PASS or FAIL and exits non-zero on FAIL. Standard library only.
Keys come from this PowerShell window ($env:...) or, if not set there, from Windows Credential
Manager (saved with scripts/leadlock_secrets.py). Keys are never printed.

  new-keys                  0.1  Anthropic/Airtable keys (and Resend, once saved at 1.5) work, with only the needed permissions
  old-keys                  0.1  every old key in the .txt files is rejected (run BEFORE deleting them)
  keys-gone                 0.1  no plain-text key files left in the AI-Business folder
  retired --service NAME    rotation  the old key you paste (hidden) is rejected by the service
  twilio                    1.1  Twilio API key works (read-only: lists your numbers)
  anthropic                 1.4  Anthropic key works (one tiny request, < $0.01)
  a2p                       2.4  texting campaign approved and the number attached (read-only)
  resend --from ADDRESS     1.5  sends one test email to FMR_TEST_EMAIL through Resend
  airtable [--client ID]    2.1/2.2  tables + fields match airtable-schema.md; Clients rows are set up
  sample URL --shape s3|s6  3.x  post one sample so a new Make webhook learns its fields
  s6                        3.1  S6 logs a test alert to Errors (and texts/emails you)
  s3                        3.2  S3 answers a test lead and logs it
  lead --email/--phone      4.x/6.1  show a lead's status, reply speed and notes
  old-webhook               6.2  the old public Make webhook no longer accepts data
  cleanweek [--start DATE]  6.4  per day: did the 8:00 S11 health check pass (read-only)

Environment variables per check are listed in SETUP.md next to each step.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DOC = ROOT / "automation" / "leadlock" / "airtable-schema.md"
OLD_WEBHOOK = "https://hook.us2.make.com/v81x9ipidf4uemcairdjwes60tvqkc4e"
KEY_FILES = ["ClaudeAPIKey.txt", "Sengrid API Key.txt", "AIrtable-Token.txt", "Leadlock-Real API.txt"]


# --------------------------------------------------------------------------- helpers
# Secrets are read from this PowerShell window first, then from Windows Credential Manager
# (saved with scripts/leadlock_secrets.py). Non-secret settings (URLs, ids) come from env vars only.
KEYRING_NAMES = {
    "ANTHROPIC_API_KEY": "anthropic", "RESEND_KEY": "resend", "AIRTABLE_TOKEN": "airtable",
    "TWILIO_ACCOUNT_SID": "twilio_account_sid", "TWILIO_API_KEY": "twilio_api_key",
    "TWILIO_API_SECRET": "twilio_api_secret", "FMR_INTERNAL_KEY": "internal_key",
}


def _from_keyring(env_name: str):
    name = KEYRING_NAMES.get(env_name)
    if not name:
        return None
    try:
        import keyring
        return keyring.get_password("LeadLock", name)
    except Exception:
        return None


def need(*names: str) -> list[str]:
    values = {n: os.environ.get(n) or _from_keyring(n) for n in names}
    missing = [n for n, v in values.items() if not v]
    if missing:
        hints = []
        for n in missing:
            if n in KEYRING_NAMES:
                hints.append(f"python scripts/leadlock_secrets.py set {KEYRING_NAMES[n]}")
            else:
                hints.append(f'$env:{n}="..."')
        sys.exit("FAIL: missing " + ", ".join(missing) + ". Provide them with:\n  " + "\n  ".join(hints))
    return [values[n] for n in names]


def call(url, *, method="GET", body=None, headers=None, form=None, timeout=30):
    data, hdrs = None, dict(headers or {})
    if body is not None:
        data, hdrs["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif form is not None:
        data, hdrs["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() or "{}"
            return r.status, (json.loads(raw) if raw.strip().startswith(("{", "[")) else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def done(ok: bool, msg: str):
    print(("PASS: " if ok else "FAIL: ") + msg)
    sys.exit(0 if ok else 1)


def airtable_get(path, params=None):
    token, base = need("AIRTABLE_TOKEN", "AIRTABLE_BASE_ID")
    url = f"https://api.airtable.com/v0/{base}/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return call(url, headers={"Authorization": f"Bearer {token}"})


def find_leads(formula):
    status, data = airtable_get("Leads", {"filterByFormula": formula})
    if status != 200:
        sys.exit(f"FAIL: Airtable returned {status}: {data}")
    return data.get("records", [])


def tagged(email, tag):
    local, _, domain = email.partition("@")
    return f"{local}+{tag}@{domain}"


# --------------------------------------------------------------------------- checks
def keys_gone(a):
    folder = key_folder(a)
    if not folder.is_dir():
        sys.exit(f"FAIL: folder not found: {folder}. Pass --folder <path to AI-Business>.")
    found = [n for n in KEY_FILES if (folder / n).exists()]
    suspicious = [p.name for p in folder.glob("*.txt")
                  if re.search(r"key|token|secret|api", p.name, re.I) and p.name not in found]
    print(f"Checked {folder}")
    for n in found + suspicious:
        print("  still there:", n)
    done(not found and not suspicious, "no plain-text key files found" if not (found or suspicious)
         else "delete the files listed above (after their keys are revoked), then empty the Recycle Bin")


# Read-only "who am I" calls: they cost nothing and change nothing.
def anthropic_whoami(key):
    return call("https://api.anthropic.com/v1/models?limit=1",
                headers={"x-api-key": key, "anthropic-version": "2026-10-21"})


def sendgrid_whoami(key):
    return call("https://api.sendgrid.com/v3/scopes", headers={"Authorization": f"Bearer {key}"})


def airtable_whoami(key):
    return call("https://api.airtable.com/v0/meta/whoami", headers={"Authorization": f"Bearer {key}"})


RESEND_HDR = {"User-Agent": "leadlock-verify/1.0"}


def resend_whoami(key):
    """200 if the key works. A 'Sending access' key can't list domains: Resend answers 401
    restricted_api_key, which still proves the key is valid, so it's reported as 200 + restricted."""
    st, data = call("https://api.resend.com/domains", headers={"Authorization": f"Bearer {key}", **RESEND_HDR})
    if st == 401 and isinstance(data, dict) and data.get("name") == "restricted_api_key":
        return 200, {"restricted": True}
    if st == 200:
        return 200, {"restricted": False, "domains": data.get("data", []) if isinstance(data, dict) else []}
    return st, data


OLD_KEY_SERVICES = {  # file -> services to try (the key text is never printed)
    "ClaudeAPIKey.txt": ["Anthropic"],
    "Leadlock-Real API.txt": ["Anthropic", "SendGrid", "Airtable"],
    "AIrtable-Token.txt": ["Airtable"],
    "Sengrid API Key.txt": ["SendGrid"],
}
WHOAMI = {"Anthropic": anthropic_whoami, "SendGrid": sendgrid_whoami, "Airtable": airtable_whoami,
          "Resend": resend_whoami}


def key_folder(a):
    return Path(a.folder) if getattr(a, "folder", None) else next(
        (p for p in Path(__file__).resolve().parents if p.name.lower() == "ai-business"), Path.cwd())


def old_keys(a):
    """Before deleting the .txt files: prove every old key is now rejected by its service."""
    folder = key_folder(a)
    ok, checked = True, 0
    for name, services in OLD_KEY_SERVICES.items():
        path = folder / name
        if not path.exists():
            print(f"  skip {name}: file already deleted (can't test it any more)")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        tokens = [t for t in re.findall(r"[A-Za-z0-9_\-\.]{20,}", text)]
        if not tokens:
            print(f"  ? {name}: no key-looking text found")
            continue
        for service in services:
            for t in tokens:
                status, _ = WHOAMI[service](t)
                checked += 1
                alive = status == 200
                if alive:
                    ok = False
                print(f"  {'FAIL' if alive else 'PASS'} {name} on {service}: "
                      f"{'STILL WORKS - revoke it' if alive else f'rejected (HTTP {status})'}")
    done(ok and checked > 0, "every old key is rejected. You can delete the .txt files now" if ok and checked
         else ("no old key files left to test" if not checked else "revoke the keys marked FAIL, then run this again"))


def retired(a):
    """During a rotation: prove the OLD key (typed hidden, never stored) is now rejected."""
    import getpass
    service = {"anthropic": "Anthropic", "sendgrid": "SendGrid", "airtable": "Airtable",
               "resend": "Resend"}[a.service]
    old = getpass.getpass(f"Paste the OLD {service} key (hidden; it is not saved anywhere): ").strip()
    if not old:
        sys.exit("FAIL: nothing entered")
    status, _ = WHOAMI[service](old)
    done(status != 200, f"the old {service} key is rejected (HTTP {status})" if status != 200
         else f"the old {service} key STILL WORKS - revoke it in {service}, then run this again")


def new_keys(a):
    """New keys work and have only the permissions LeadLock needs."""
    ant, at = need("ANTHROPIC_API_KEY", "AIRTABLE_TOKEN")
    ok = True
    st, _ = anthropic_whoami(ant)
    print(f"  {'PASS' if st == 200 else 'FAIL'} Anthropic key works (HTTP {st})")
    ok &= st == 200
    # Email: Resend replaced SendGrid at step 1.5. Checked once the key is saved.
    rs = os.environ.get("RESEND_KEY") or _from_keyring("RESEND_KEY")
    if rs:
        st, data = resend_whoami(rs)
        good = st == 200 and data.get("restricted") is True
        print(f"  {'PASS' if good else 'FAIL'} Resend key works and is Sending access only (HTTP {st})"
              + ("" if good else " (create it with Permission = Sending access, Domain = firstminutereply.com)"))
        ok &= good
    else:
        print("  note: no Resend key saved yet (step 1.5), so email isn't checked")
    # Airtable's whoami doesn't list a personal access token's scopes, so test each one directly.
    hdr = {"Authorization": f"Bearer {at}"}
    st, data = call("https://api.airtable.com/v0/meta/bases", headers=hdr)
    bases = data.get("bases", []) if isinstance(data, dict) else []
    one_base = st == 200 and len(bases) == 1
    print(f"  {'PASS' if one_base else 'FAIL'} Airtable token reaches exactly 1 base"
          + (f": {bases[0]['name']}" if one_base else f" (HTTP {st}, {len(bases)} bases; limit Access to the LeadLock base)"))
    ok &= one_base
    if one_base:
        base = bases[0]["id"]
        st, data = call(f"https://api.airtable.com/v0/meta/bases/{base}/tables", headers=hdr)
        tables = data.get("tables", []) if isinstance(data, dict) else []
        print(f"  {'PASS' if st == 200 else 'FAIL'} schema.bases:read (HTTP {st})")
        ok &= st == 200
        if tables:
            t = tables[0]["id"]
            st, _ = call(f"https://api.airtable.com/v0/{base}/{t}?maxRecords=1", headers=hdr)
            print(f"  {'PASS' if st == 200 else 'FAIL'} data.records:read (HTTP {st})")
            ok &= st == 200
            # Write probe: a record with a field that can't exist. Allowed -> 422 (rejected, nothing
            # saved); not allowed -> 403. Nothing is ever created.
            st, _ = call(f"https://api.airtable.com/v0/{base}/{t}", method="POST",
                         headers=hdr, body={"records": [{"fields": {"__leadlock_permission_probe__": "x"}}]})
            can_write = st == 422
            print(f"  {'PASS' if can_write else 'FAIL'} data.records:write (HTTP {st}; probe is refused, nothing saved)")
            ok &= can_write
        else:
            print("  note: the base has no tables yet, so record read/write is checked at step 2.1")
        print("  note: Airtable can't report extra scopes; confirm on airtable.com/create/tokens the token shows exactly 3")
    done(ok, "the new keys work with the right permissions" if ok else "fix the items marked FAIL")


def twilio(a):
    sid, key, secret = need("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET")
    auth = base64.b64encode(f"{key}:{secret}".encode()).decode()
    status, data = call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/IncomingPhoneNumbers.json",
                        headers={"Authorization": "Basic " + auth})
    if status != 200:
        done(False, f"Twilio returned {status}: {data}")
    nums = [n["phone_number"] for n in data.get("incoming_phone_numbers", [])]
    print("Numbers on the account:", ", ".join(nums) or "(none)")
    done(True, "Twilio API key works")


def a2p(a):
    """2.4: read-only. PASS once the A2P campaign is approved and the number is attached."""
    key, secret = need("TWILIO_API_KEY", "TWILIO_API_SECRET")
    hdr = {"Authorization": "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode()}
    st, data = call("https://messaging.twilio.com/v1/Services", headers=hdr)
    if st != 200:
        done(False, f"Twilio returned {st}: {data}")
    approved = False
    for svc in data.get("services", []):
        _, comp = call(f"https://messaging.twilio.com/v1/Services/{svc['sid']}/Compliance/Usa2p", headers=hdr)
        _, nums = call(f"https://messaging.twilio.com/v1/Services/{svc['sid']}/PhoneNumbers", headers=hdr)
        numbers = [n["phone_number"] for n in nums.get("phone_numbers", [])] if isinstance(nums, dict) else []
        for c in comp.get("compliance", []) if isinstance(comp, dict) else []:
            status = c.get("campaign_status")
            print(f"  campaign {c.get('us_app_to_person_usecase')}: {status}; numbers {', '.join(numbers) or '(none)'}"
                  + (f"; errors {c.get('errors')}" if c.get("errors") else ""))
            approved |= status == "VERIFIED" and "+17193012546" in numbers
    done(approved, "campaign approved and +17193012546 attached - step 2.4 can be recorded" if approved
         else "not approved yet (still in review, or rejected: see status above)")


def anthropic(a):
    (key,) = need("ANTHROPIC_API_KEY")
    status, data = call("https://api.anthropic.com/v1/messages", method="POST",
                        headers={"x-api-key": key, "anthropic-version": "2026-10-21"},
                        body={"model": "claude-sonnet-5-5", "max_tokens": 16,
                              "messages": [{"role": "user", "content": "Reply with the word OK."}]})
    done(status == 200, "Anthropic key works" if status == 200 else f"Anthropic returned {status}: {data}")


def resend(a):
    key, to = need("RESEND_KEY", "FMR_TEST_EMAIL")
    status, data = call("https://api.resend.com/emails", method="POST",
                        headers={"Authorization": f"Bearer {key}", **RESEND_HDR},
                        body={"from": f"LeadLock setup check <{a.sender}>", "to": [to],
                              "reply_to": a.sender,
                              "subject": "LeadLock setup check: Resend works",
                              "text": "If this is in your inbox (not spam), step 1.5 is done."})
    ok = status == 200 and isinstance(data, dict) and data.get("id")
    done(bool(ok), f"Resend accepted the email. Check {to}: it must be in the inbox, not spam"
         if ok else f"Resend returned {status}: {data}")


def expected_schema():
    tables, current = {}, None
    for line in SCHEMA_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"## Table `(\w+)`", line)
        if m:
            current = tables.setdefault(m.group(1), [])
            continue
        if line.startswith("## "):
            current = None
        if current is not None and line.startswith("| `"):
            first_cell = line.split("|")[1]
            current += re.findall(r"`([a-z_]+)`", first_cell)
    return tables


def airtable(a):
    token, base = need("AIRTABLE_TOKEN", "AIRTABLE_BASE_ID")
    status, data = call(f"https://api.airtable.com/v0/meta/bases/{base}/tables",
                        headers={"Authorization": f"Bearer {token}"})
    if status != 200:
        done(False, f"Airtable returned {status}: {data}. The token needs the schema.bases:read scope "
                    "and access to this base.")
    have = {t["name"]: {f["name"] for f in t["fields"]} for t in data["tables"]}
    ok = True
    for table, fields in expected_schema().items():
        if table not in have:
            print(f"  FAIL table {table}: missing")
            ok = False
            continue
        missing = [f for f in fields if f not in have[table]]
        print(f"  {'PASS' if not missing else 'FAIL'} table {table}: {len(fields) - len(missing)}/{len(fields)} fields"
              + (f"; missing: {', '.join(missing)}" if missing else ""))
        ok &= not missing
    if not ok:
        done(False, "fix the tables/fields above (names must match airtable-schema.md exactly)")

    status, data = airtable_get("Clients")
    rows = {r["fields"].get("client_id"): r for r in data.get("records", [])}
    wanted = [a.client] if a.client else ["firstminutereply", "leadlock-health"]
    for cid in wanted:
        r = rows.get(cid)
        if not r:
            print(f"  FAIL Clients row {cid}: not found")
            ok = False
            continue
        f, problems = r["fields"], []
        if not f.get("active"):
            problems.append("active not ticked")
        if not f.get("from_email"):
            problems.append("from_email blank")
        if cid == "leadlock-health":
            if f.get("owner_phone"):
                problems.append("owner_phone must be blank")
            if f.get("followup_enabled") or f.get("weekly_report") or f.get("urgent_call"):
                problems.append("followup_enabled, weekly_report and urgent_call must be unticked")
        else:
            for need_f in ("business_name", "twilio_from", "owner_phone", "form_hosts", "timezone"):
                if not f.get(need_f):
                    problems.append(f"{need_f} blank")
            if f.get("twilio_from") and not re.fullmatch(r"\+1\d{10}", f["twilio_from"]):
                problems.append("twilio_from must look like +17193012546")
        print(f"  {'PASS' if not problems else 'FAIL'} Clients row {cid} (record id {r['id']})"
              + (": " + "; ".join(problems) if problems else ""))
        ok &= not problems
    done(ok, "Airtable base matches the schema and the Clients rows are set up" if ok
         else "fix the items marked FAIL above")


def sample(a):
    shapes = {
        "s3": {"auth": "sample", "client_record_id": "recSAMPLE000000000", "client_id": "sample",
               "name": "Sample Lead", "email": "sample@example.com", "phone": "+15125550142", "sms_ok": "false",
               "consent_text": "sample", "company": "", "service": "AC not cooling", "message": "sample",
               "zip": "78701", "source": "website", "campaign": "", "dedupe_key": "sample", "received_at": "now"},
        "s6": {"auth": "sample", "scenario": "sample", "step": "sample", "detail": "sample",
               "lead_email": "", "lead_phone": "", "client_id": ""},
    }
    status, _ = call(a.url, method="POST", body=shapes[a.shape])
    print(f"HTTP {status}. The sample uses a wrong auth key on purpose, so the scenario stops at its first "
          "filter. It's only for teaching the webhook its fields.")


def s6(a):
    url, key = need("FMR_S6_URL", "FMR_INTERNAL_KEY")
    tag = "setup_check_" + uuid.uuid4().hex[:6]
    status, _ = call(url, method="POST", body={"auth": key, "scenario": "setup", "step": tag,
                                               "detail": "LeadLock setup check 3.1 - you can ignore this",
                                               "lead_email": "", "lead_phone": "", "client_id": "setup"})
    if status >= 400:
        done(False, f"S6 webhook returned HTTP {status}")
    for _ in range(12):
        time.sleep(5)
        st, data = airtable_get("Errors", {"filterByFormula": f"{{step}}='{tag}'"})
        if st == 200 and data.get("records"):
            done(True, "Errors row found. Also confirm the text and email reached you")
    done(False, "no Errors row after 60s. Open S6's execution history in Make to see where it stopped")


def s3(a):
    url, key, rec, phone, email = need("FMR_S3_URL", "FMR_INTERNAL_KEY", "FMR_CLIENT_RECORD_ID",
                                       "FMR_TEST_PHONE", "FMR_TEST_EMAIL")
    lead_email = tagged(email, "ll-s3-" + uuid.uuid4().hex[:6])
    payload = {"auth": key, "client_record_id": rec, "client_id": "firstminutereply", "name": "Setup Check",
               "email": lead_email, "phone": phone, "sms_ok": "true", "consent_text": "Setup check",
               "company": "", "service": "AC not cooling", "message": "Upstairs is 84 degrees.",
               "zip": "80903", "source": "website", "campaign": "setup-check",
               "dedupe_key": "setup|" + lead_email, "received_at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())}
    status, _ = call(url, method="POST", body=payload)
    if status >= 400:
        done(False, f"S3 webhook returned HTTP {status}")
    for _ in range(18):
        time.sleep(5)
        rows = find_leads(f"{{email}}='{lead_email}'")
        if rows:
            f = rows[0]["fields"]
            print(f"  status={f.get('status')} ai_used={f.get('ai_used')} response_seconds={f.get('response_seconds')}")
            print(f"  sms_text={f.get('sms_text', '')!r}")
            ok = f.get("status") == "Contacted" and f.get("ai_used") == "true"
            done(ok, "S3 answered and logged the lead. Confirm the text, email and contractor alert arrived"
                 if ok else "lead logged but not as expected (ai_used false means Claude failed; check S6 alerts)")
    done(False, "no Leads row after 90s. Open S3's execution history in Make to see where it stopped")


def lead(a):
    parts = []
    if a.email:
        parts.append(f"{{email}}='{a.email}'")
    if a.phone:
        parts.append(f"{{phone}}='{a.phone}'")
    if a.source:
        parts.append(f"{{source}}='{a.source}'")
    if not parts:
        sys.exit("Give --email or --phone")
    rows = find_leads("AND(" + ",".join(parts) + ")")
    for r in rows:
        f = r["fields"]
        print(f"- {f.get('name')} {f.get('phone', '')} {f.get('email', '')} | status: {f.get('status')} | "
              f"source: {f.get('source')} | response_seconds: {f.get('response_seconds')} | "
              f"contractor_note: {f.get('contractor_note', '')} | follow_up_count: {f.get('follow_up_count')}")
    print(f"{len(rows)} row(s)")


def old_webhook(a):
    status, body = call(OLD_WEBHOOK, method="POST", body={"setup_check": "old webhook should be gone"})
    gone = status in (404, 410) or "no scenario listening" in str(body).lower()
    done(gone, "old webhook is gone" if gone
         else f"old webhook still answers (HTTP {status}: {str(body)[:80]}). Delete the old scenario and its webhook in Make")


def cleanweek(a):
    """6.4: read-only. One line per day of the clean week: did the 8:00 S11 health check pass?

    A day passes when S11 finished successfully that day and sent no "FirstMinuteReply daily check"
    problem text (S11 texts the owner only when there were errors or the test lead failed).
    Errors logged that day are listed so they can be explained. Changes nothing anywhere.
    """
    import datetime as dt
    tz = dt.timezone(dt.timedelta(hours=-7), "MST")   # Colorado, standard time (Dec 4-10)
    start = dt.date.fromisoformat(a.start)
    days = [start + dt.timedelta(days=i) for i in range(7)]
    today = dt.datetime.now(tz).date()
    os.environ.setdefault("AIRTABLE_BASE_ID", "appqkBtpYqW4UJtjp")

    try:
        import keyring
        mtok = keyring.get_password("LeadLock", "make_api_token")
    except Exception:
        mtok = None
    if not mtok:
        sys.exit("FAIL: no Make API token saved (python scripts/leadlock_secrets.py set make_api_token)")
    st, logs = call("https://us2.make.com/api/v2/scenarios/7294345/logs?pg[limit]=50",
                    headers={"Authorization": f"Token {mtok}", "User-Agent": "leadlock-verify/1.0"})
    if st != 200:
        sys.exit(f"FAIL: Make returned {st}")
    runs = {}
    for x in logs.get("scenarioLogs", []):
        if x.get("eventType") != "EXECUTION_END":
            continue
        t = dt.datetime.fromisoformat(x["timestamp"].replace("Z", "+00:00")).astimezone(tz)
        runs.setdefault(t.date(), []).append(x.get("status"))

    sid, key, secret = need("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET")
    hdr = {"Authorization": "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode()}
    st, msgs = call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json?"
                    + urllib.parse.urlencode({"From": "+17193012546", "PageSize": "200",
                                              "DateSent>": start.isoformat()}), headers=hdr)
    if st != 200:
        sys.exit(f"FAIL: Twilio returned {st}")
    problem = {}
    for msg in msgs.get("messages", []):
        if msg["body"].startswith(("FirstMinuteReply daily check", "LeadLock daily check")):
            sent = dt.datetime.strptime(msg["date_created"], "%a, %d %b %Y %H:%M:%S %z").astimezone(tz)
            problem.setdefault(sent.date(), msg["body"][:120])

    since = dt.datetime.combine(start, dt.time(0, tzinfo=tz)).astimezone(dt.timezone.utc)
    st, errs = airtable_get("Errors", {"filterByFormula": f"IS_AFTER(CREATED_TIME(),'{since:%Y-%m-%dT%H:%M:%S.000Z}')",
                                       "pageSize": "100"})
    if st != 200:
        sys.exit(f"FAIL: Airtable returned {st}")
    err_by_day = {}
    for e in errs.get("records", []):
        t = dt.datetime.fromisoformat(e["createdTime"].replace("Z", "+00:00")).astimezone(tz)
        f = e["fields"]
        err_by_day.setdefault(t.date(), []).append(f"{f.get('scenario', '?')}/{f.get('step', '?')}")

    passed = 0
    for d in days:
        ok_run = 1 in runs.get(d, [])
        if d > today or (d == today and not runs.get(d)):
            line = "waiting (S11 runs at 8:00)"
        elif ok_run and d not in problem:
            passed += 1
            line = "PASS"
        elif not runs.get(d):
            line = "FAIL - S11 did not run"
        else:
            line = "FAIL - " + (problem.get(d) or "S11 run did not finish successfully")
        extra = f"; errors logged: {', '.join(err_by_day[d])}" if d in err_by_day else ""
        print(f"  {d:%a %b %d}: {line}{extra}")
    print(f"{passed} of 7 days passed so far")
    done(passed == 7, "clean week complete - step 6.4 can be recorded" if passed == 7
         else "clean week not complete yet")



def newclients(a):
    """First-client watch: any Clients row besides the two internal ones means a client has signed."""
    os.environ.setdefault("AIRTABLE_BASE_ID", "appqkBtpYqW4UJtjp")
    status, data = airtable_get("Clients?fields%5B%5D=client_id&fields%5B%5D=active")
    if status != 200:
        done(False, f"Airtable returned {status}: {data}")
    internal = {"firstminutereply", "leadlock-health"}
    real = [r["fields"] for r in data.get("records", [])
            if r["fields"].get("client_id") not in internal
            and not str(r["fields"].get("client_id", "")).startswith("test-")]   # test-* rows are test clients
    for f in real:
        print(f"  client row: {f.get('client_id')} (active: {bool(f.get('active'))})")
    if real:
        done(False, "FIRST CLIENT FOUND: upgrade Airtable to a paid plan now, then set S4 back to every 60 minutes")
    done(True, "no client rows yet; Airtable Free and S4 every 3 h are still fine")



def balance(a):
    """Twilio prepaid balance. FAIL below the floor so a daily task can warn before texts stop at $0."""
    sid, key, secret = need("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET")
    auth = base64.b64encode(f"{key}:{secret}".encode()).decode()
    status, data = call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Balance.json",
                        headers={"Authorization": "Basic " + auth})
    if status != 200:
        done(False, f"Twilio returned {status}: {data}")
    bal = float(data.get("balance", 0))
    print(f"  Twilio balance: ${bal:.2f} {data.get('currency', '')}")
    if bal < a.floor:
        done(False, f"LOW BALANCE: under ${a.floor:.2f}. Add funds or turn on auto-recharge now; at $0 all texts and calls stop")
    done(True, f"balance is above ${a.floor:.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("keys-gone"); p.add_argument("--folder"); p.set_defaults(fn=keys_gone)
    p = sub.add_parser("old-keys"); p.add_argument("--folder"); p.set_defaults(fn=old_keys)
    sub.add_parser("new-keys").set_defaults(fn=new_keys)
    p = sub.add_parser("retired", help="rotation: prove an old key is rejected")
    p.add_argument("--service", choices=["anthropic", "airtable", "resend", "sendgrid"], required=True)
    p.set_defaults(fn=retired)
    sub.add_parser("twilio").set_defaults(fn=twilio)
    sub.add_parser("a2p").set_defaults(fn=a2p)
    sub.add_parser("anthropic").set_defaults(fn=anthropic)
    p = sub.add_parser("resend"); p.add_argument("--from", dest="sender", required=True); p.set_defaults(fn=resend)
    p = sub.add_parser("airtable"); p.add_argument("--client"); p.set_defaults(fn=airtable)
    p = sub.add_parser("sample"); p.add_argument("url"); p.add_argument("--shape", choices=["s3", "s6"], required=True)
    p.set_defaults(fn=sample)
    sub.add_parser("s6").set_defaults(fn=s6)
    sub.add_parser("s3").set_defaults(fn=s3)
    p = sub.add_parser("lead"); p.add_argument("--email"); p.add_argument("--phone"); p.add_argument("--source")
    p.set_defaults(fn=lead)
    sub.add_parser("old-webhook").set_defaults(fn=old_webhook)
    p = sub.add_parser("balance", help="Twilio balance; FAIL under --floor")
    p.add_argument("--floor", type=float, default=5.0); p.set_defaults(fn=balance)
    sub.add_parser("newclients", help="first-client watch (Airtable upgrade reminder)").set_defaults(fn=newclients)
    p = sub.add_parser("cleanweek"); p.add_argument("--start", default="2026-12-04"); p.set_defaults(fn=cleanweek)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
