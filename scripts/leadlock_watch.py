"""LeadLock daily watch: two read-only reports, run every 24 hours by a scheduled task.

  ops        Is everything automated, running without errors, and doing its job?
             - all 11 Make scenarios on, valid, nothing queued, schedules due, no failed runs in 24 h
             - the 8:00 S11 test lead went through S3 end to end today
             - outcomes for real leads (last 72 h): every lead answered, answer speed, AI used,
               first text sent, 24 h follow-up not missed, no failed/undelivered texts
             - services: Twilio balance + texting approval, Anthropic, Resend, Airtable, website up
  security   Is anything exposed or wrong, especially as clients are added?
             - website: private folders/files return 404, HTTPS forced, certificate valid, form protected
             - no live key in the repo, the live site, or any text file in the AI-Business folder
             - keys still least-privilege (Resend sending-only, Airtable one base)
             - Make: every scenario confidential, only the expected webhooks, deployed = reviewed code
             - Twilio: numbers point at our webhooks, calls US-only, $20/day spending alarm present
             - per client: required settings present, each lead linked only to its own client,
               texts only to consented leads / owners, nobody texted after opting out
             - email domain has SPF and DMARC
  all        both (one shared set of reads; about 4 Airtable calls)

Prints PASS / WARN / FAIL lines, saves a report with no lead names, emails or full phone numbers
to AI-Business/LeadLock reports/, and exits 1 if anything FAILs. Changes nothing anywhere.
Keys come from Windows Credential Manager (leadlock_secrets.py) and are never printed.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import re
import socket
import ssl
import subprocess
import sys
import urllib.parse
from pathlib import Path

import leadlock_verify as v

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINTS = ROOT / "automation" / "leadlock" / "blueprints"
AI_BUSINESS = next((p for p in Path(__file__).resolve().parents if p.name.lower() == "ai-business"), ROOT.parent)
REPORTS = AI_BUSINESS / "LeadLock reports"
BASE_ID = "appqkBtpYqW4UJtjp"
TEAM = 2509944
MAKE = "https://us2.make.com/api/v2"
SITE = "https://www.firstminutereply.com"
DOMAIN = "firstminutereply.com"
TEST_PHONES = {"+17198889873"}          # Google Voice test number (allowed recipient)
INTERNAL = {"firstminutereply", "leadlock-health"}

# scenario id -> (short name, local blueprint file, max hours between scheduled runs or None)
SCENARIOS = {
    7293621: ("S1 website intake", "S1-web-intake.json", None),
    7293745: ("S2 lead-ads webhook", "S2-facebook-intake.json", None),
    7307917: ("S2 FB firstminutereply", "S2-fb-firstminutereply.json", None),
    7293487: ("S3 process lead", "S3-process-lead.json", None),
    7294401: ("S4 24h follow-up", "S4-followup-24h.json", 4),
    7293798: ("S5 SMS replies", "S5-sms-replies.json", None),
    7268833: ("S6 error alert", "S6-error-alert.json", None),
    7294190: ("S7 missed call", "S7-missed-call.json", None),
    7294344: ("S8 weekly report", "S8-weekly-report.json", 24 * 7 + 2),
    7294342: ("S10 data retention", "S10-data-retention.json", 26),
    7294345: ("S11 health check", "S11-health-check.json", 26),
}
EXPECTED_HOOKS = {3140981, 3141005, 3145133, 3140950, 3141020, 3133266, 3141150}
# Errors-table steps written on purpose by setup checks; anything else in 24 h is a real error.
TEST_STEPS = re.compile(r"^(setup_check_|test|health)", re.I)

NOW = dt.datetime.now(dt.timezone.utc)
results: list[tuple[str, str, str, str]] = []   # (section, level, check, detail)
_cache: dict = {}


def add(section, level, check, detail=""):
    results.append((section, level, check, detail))
    print(f"  {level:<4} {check}" + (f": {detail}" if detail else ""))


def mask(phone) -> str:
    p = str(phone or "")
    return ("..." + p[-4:]) if len(p) >= 4 else "(none)"


def ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        try:
            return dt.datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %z")
        except ValueError:
            return None


# --------------------------------------------------------------------------- shared reads (cached)
def make(path):
    import keyring
    tok = keyring.get_password("LeadLock", "make_api_token")
    if not tok:
        sys.exit("FAIL: no Make API token saved (python scripts/leadlock_secrets.py set make_api_token)")
    return v.call(MAKE + path, headers={"Authorization": f"Token {tok}", "User-Agent": "leadlock-watch/1.0"})


def cached(key, fn):
    if key not in _cache:
        _cache[key] = fn()
    return _cache[key]


def scenarios():
    st, d = make(f"/scenarios?teamId={TEAM}&pg[limit]=100")
    return {s["id"]: s for s in d.get("scenarios", [])} if st == 200 else None


def scenario_logs(sid):
    st, d = make(f"/scenarios/{sid}/logs?pg[limit]=50")
    return d.get("scenarioLogs", []) if st == 200 else None


def blueprint(sid):
    st, d = make(f"/scenarios/{sid}/blueprint")
    return d["response"]["blueprint"] if st == 200 else None


def airtable_all(table, formula=None, fields=None):
    params = []
    if formula:
        params.append(("filterByFormula", formula))
    for f in fields or []:
        params.append(("fields[]", f))
    params.append(("pageSize", "100"))
    rows, offset = [], None
    while True:
        q = params + ([("offset", offset)] if offset else [])
        st, d = v.airtable_get(table + "?" + urllib.parse.urlencode(q))
        if st != 200:
            return None
        rows += d.get("records", [])
        offset = d.get("offset")
        if not offset:
            return rows


def clients():
    return airtable_all("Clients")


def recent_leads():
    since = (NOW - dt.timedelta(hours=72)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return airtable_all("Leads", f"IS_AFTER(CREATED_TIME(),'{since}')", [
        "client_id", "client", "business_name", "twilio_from", "phone", "email", "status", "sms_ok", "sms_text",
        "ai_used", "logged_at", "received_at", "response_seconds", "followup_enabled", "follow_up_count",
        "followed_up_at", "source", "campaign"])


def twilio_hdr():
    sid, key, sec = v.need("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET")
    return sid, {"Authorization": "Basic " + base64.b64encode(f"{key}:{sec}".encode()).decode()}


def twilio_messages(from_numbers):
    sid, hdr = twilio_hdr()
    out = []
    for num in from_numbers:
        q = urllib.parse.urlencode({"From": num, "PageSize": "500",
                                    "DateSent>": (NOW - dt.timedelta(hours=24)).date().isoformat()})
        st, d = v.call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json?{q}", headers=hdr)
        if st != 200:
            return None
        for m_ in d.get("messages", []):
            t = ts(m_.get("date_created"))
            if t and t >= NOW - dt.timedelta(hours=24):
                out.append(m_)
    return out


def client_numbers(cl):
    return sorted({c["fields"].get("twilio_from") for c in cl if c["fields"].get("twilio_from")})


# --------------------------------------------------------------------------- OPS
def ops():
    S = "ops"
    print("\n== OPS: automated, running, doing its job")
    sc = cached("scenarios", scenarios)
    if sc is None:
        add(S, "FAIL", "Make API", "could not list scenarios")
    else:
        for sid, (name, _, max_gap) in SCENARIOS.items():
            s = sc.get(sid)
            if not s:
                add(S, "FAIL", name, "scenario missing in Make")
                continue
            problems = []
            if not s.get("isActive"):
                problems.append("switched OFF")
            if s.get("isPaused"):
                problems.append("paused")
            if s.get("isinvalid"):
                problems.append("marked invalid")
            if s.get("dlqCount"):
                problems.append(f"{s['dlqCount']} run(s) stuck in the queue")
            if max_gap:
                nxt = ts(s.get("nextExec"))
                if not nxt or nxt < NOW - dt.timedelta(minutes=30):
                    problems.append("next scheduled run is missing or overdue")
            logs = cached(f"logs{sid}", lambda sid=sid: scenario_logs(sid))
            if logs is None:
                add(S, "FAIL", name, "could not read its run history from Make")
                continue
            ends = [x for x in logs if x.get("eventType") == "EXECUTION_END"]
            day = [x for x in ends if (ts(x.get("timestamp")) or NOW) >= NOW - dt.timedelta(hours=24)]
            failed = [x for x in day if x.get("status") == 3]
            last_ok = max((ts(x["timestamp"]) for x in day if x.get("status") in (1, 2)), default=None)
            open_fail = [x for x in failed if not last_ok or ts(x["timestamp"]) > last_ok]
            if open_fail:
                msg = " ".join(((open_fail[0].get("error") or {}).get("message", "")).split())[:90]
                problems.append(f"{len(open_fail)} failed run(s) in 24 h with no successful run since, latest: {msg}")
            if max_gap:
                ok_runs = [x for x in ends if x.get("status") in (1, 2)]
                last = max((ts(x["timestamp"]) for x in ok_runs), default=None)
                young = (ts(s.get("created")) or NOW) > NOW - dt.timedelta(hours=max_gap)   # not due yet
                if not young and (not last or last < NOW - dt.timedelta(hours=max_gap)):
                    problems.append(f"no successful run in the last {max_gap} h")
            recovered = len(failed) - len(open_fail)
            detail = "; ".join(problems) or (f"{len(day)} run(s) in 24 h"
                                             + (f", {recovered} failed earlier but later runs succeeded" if recovered else ""))
            add(S, "FAIL" if problems else ("WARN" if recovered else "PASS"), name, detail)

    cl = cached("clients", clients)
    leads = cached("leads", recent_leads)
    if cl is None or leads is None:
        add(S, "FAIL", "Airtable", "could not read Clients/Leads")
        return
    by_client = {c["fields"].get("client_id"): c for c in cl}

    # End-to-end proof: S11 sends a test lead through S3 (Claude, Airtable) every day at 8:00, checks it
    # arrived, then deletes it. It texts the owner "LeadLock daily check: ..." only when something failed.
    s11 = [x for x in (cached("logs7294345", lambda: scenario_logs(7294345)) or [])
           if x.get("eventType") == "EXECUTION_END" and x.get("status") in (1, 2)
           and (ts(x.get("timestamp")) or NOW) >= NOW - dt.timedelta(hours=26)]
    msgs = cached("msgs", lambda: twilio_messages(client_numbers(cl)))
    problem = [x for x in msgs or [] if str(x.get("body", "")).startswith("LeadLock daily check")]
    add(S, "PASS" if s11 and msgs is not None and not problem else "FAIL",
        "End-to-end test lead (S11 -> S3 -> Claude -> Airtable)",
        "today's test lead passed" if s11 and not problem
        else ("S11 reported a problem: " + problem[0]["body"][:90] if problem else "S11 did not finish in the last 26 h"))

    # Outcomes for real leads.
    real = [r for r in leads if r["fields"].get("client_id") not in ("leadlock-health",)
            and not str(r["fields"].get("client_id", "")).startswith("test-")]
    unanswered, slow, very_slow, no_ai, no_sms, missed_fu = [], [], [], [], [], []
    for r in real:
        f, created = r["fields"], ts(r.get("createdTime")) or NOW
        age_h = (NOW - created).total_seconds() / 3600
        if not f.get("logged_at"):
            if age_h > 10 / 60:
                unanswered.append(r)
            continue
        secs = f.get("response_seconds")
        if isinstance(secs, (int, float)):
            if secs > 300:
                very_slow.append(secs)
            elif secs > 60:
                slow.append(secs)
        if f.get("ai_used") != "true":
            no_ai.append(r)
        if f.get("sms_ok") == "true" and not f.get("sms_text"):
            no_sms.append(r)
        if (f.get("followup_enabled") == "true" and f.get("status") == "Contacted"
                and not f.get("follow_up_count") and age_h > 36):
            missed_fu.append(r)
    speeds = sorted(r["fields"]["response_seconds"] for r in real
                    if isinstance(r["fields"].get("response_seconds"), (int, float)))
    if not real:
        add(S, "PASS", "Real leads (72 h)", "none yet; the S11 test lead above proves the path works")
    else:
        med = speeds[len(speeds) // 2] if speeds else None
        add(S, "PASS", "Real leads (72 h)", f"{len(real)} lead(s); median answer {med} s")
        add(S, "FAIL" if unanswered else "PASS", "Every lead answered",
            f"{len(unanswered)} lead(s) older than 10 min with no reply logged" if unanswered else "all answered")
        add(S, "FAIL" if very_slow else ("WARN" if slow else "PASS"), "Answer speed (goal: under 60 s)",
            f"{len(very_slow)} over 5 min, {len(slow)} over 60 s" if (slow or very_slow) else "all under 60 s")
        add(S, "WARN" if no_ai else "PASS", "Claude wrote the reply",
            f"{len(no_ai)} lead(s) got the safe fallback text (check S6 alerts / Anthropic credit)" if no_ai
            else "AI used for every lead")
        add(S, "FAIL" if no_sms else "PASS", "First text sent to consented leads",
            f"{len(no_sms)} consented lead(s) have no text logged" if no_sms else "ok")
        add(S, "FAIL" if missed_fu else "PASS", "24 h follow-up",
            f"{len(missed_fu)} lead(s) older than 36 h never followed up" if missed_fu else "none missed")

    # Errors table (last 24 h), excluding deliberate setup-check rows.
    since = (NOW - dt.timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    errs = cached("errors", lambda: airtable_all("Errors", f"IS_AFTER(CREATED_TIME(),'{since}')",
                                                 ["scenario", "step", "client_id"]))
    if errs is None:
        add(S, "FAIL", "Errors table", "could not read")
    else:
        real_errs = [e["fields"] for e in errs if not TEST_STEPS.match(str(e["fields"].get("step", "")))]
        add(S, "FAIL" if real_errs else "PASS", "Errors logged in 24 h",
            ", ".join(f"{e.get('scenario')}/{e.get('step')}" for e in real_errs[:6]) if real_errs else "none")

    # Text delivery.
    msgs = cached("msgs", lambda: twilio_messages(client_numbers(cl)))
    if msgs is None:
        add(S, "FAIL", "Twilio message log", "could not read")
    else:
        out = [x for x in msgs if str(x.get("direction", "")).startswith("outbound")]
        bad = [x for x in out if x.get("status") in ("failed", "undelivered")]
        add(S, "FAIL" if bad else "PASS", "Texts delivered (24 h)",
            f"{len(bad)} of {len(out)} failed: " + ", ".join(f"{mask(x['to'])} error {x.get('error_code')}"
                                                          for x in bad[:5]) if bad else f"{len(out)} sent, none failed")

    # Services.
    sid, hdr = twilio_hdr()
    st, d = v.call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Balance.json", headers=hdr)
    bal = float(d.get("balance", 0)) if st == 200 else None
    add(S, "FAIL" if bal is None or bal < 5 else ("WARN" if bal < 10 else "PASS"), "Twilio balance",
        "could not read" if bal is None else f"${bal:.2f}" + (" (texts stop at $0: top up or turn on auto-recharge)"
                                                            if bal < 10 else ""))
    st, d = v.call("https://messaging.twilio.com/v1/Services", headers=hdr)
    verified = False
    for svc in d.get("services", []) if st == 200 else []:
        _, comp = v.call(f"https://messaging.twilio.com/v1/Services/{svc['sid']}/Compliance/Usa2p", headers=hdr)
        verified |= any(c.get("campaign_status") == "VERIFIED" for c in (comp or {}).get("compliance", []))
    add(S, "PASS" if verified else "FAIL", "Texting registration (A2P)", "VERIFIED" if verified else "not verified")
    (ant,) = v.need("ANTHROPIC_API_KEY")
    st, _ = v.anthropic_whoami(ant)
    add(S, "PASS" if st == 200 else "FAIL", "Anthropic key", f"HTTP {st}")
    rs = v.os.environ.get("RESEND_KEY") or v._from_keyring("RESEND_KEY")
    st, _ = v.resend_whoami(rs) if rs else (0, None)
    add(S, "PASS" if st == 200 else "FAIL", "Resend key", f"HTTP {st}")
    st, _ = v.call(SITE + "/")
    add(S, "PASS" if st == 200 else "FAIL", "Website up", f"HTTP {st}")

    active = [c["fields"] for c in cl if c["fields"].get("active") and c["fields"].get("client_id") not in INTERNAL
              and not str(c["fields"].get("client_id", "")).startswith("test-")]
    add(S, "PASS", "Active paying clients", str(len(active)) + (
        " (first client: upgrade Airtable, turn on auto-recharge, S4 back to hourly)" if active else ""))


# --------------------------------------------------------------------------- SECURITY
def site_get(path, follow=True):
    import urllib.request
    req = urllib.request.Request(SITE + path, headers={"User-Agent": "leadlock-watch/1.0"})
    try:
        if not follow:
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            opener = urllib.request.build_opener(NoRedirect)
            r = opener.open(urllib.request.Request("http://" + DOMAIN + path), timeout=20)
        else:
            r = urllib.request.urlopen(req, timeout=20)
        return r.status, r.read().decode(errors="replace"), dict(r.headers)
    except urllib.error.HTTPError as e:   # type: ignore[attr-defined]
        return e.code, "", dict(e.headers or {})
    except Exception as e:
        return 0, str(e), {}


def secret_values():
    import keyring
    vals = {}
    for env, name in list(v.KEYRING_NAMES.items()) + [("MAKE", "make_api_token")]:
        if env == "TWILIO_ACCOUNT_SID":     # an id, not a secret
            continue
        val = keyring.get_password("LeadLock", name)
        if val and len(val) >= 12:
            vals[name] = val
    return vals


KEY_PATTERNS = [r"sk-ant-[A-Za-z0-9_\-]{20,}", r"\bre_[A-Za-z0-9]{8}_[A-Za-z0-9]{16,}", r"\bpat[A-Za-z0-9]{14}\.[a-f0-9]{40,}",
                r"\bSK[0-9a-f]{32}\b", r"\bSG\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}"]
TEXT_EXT = {".txt", ".md", ".html", ".htm", ".js", ".json", ".py", ".csv", ".yml", ".yaml", ".env", ".ini", ".cfg", ".ps1", ".xml"}


def security():
    S = "security"
    print("\n== SECURITY")
    # Website exposure.
    exposed = []
    for path in ["/automation/", "/automation/leadlock/build_blueprints.py", "/automation/leadlock/blueprints/S3-process-lead.json",
                 "/scripts/", "/scripts/leadlock_verify.py", "/scripts/leadlock_watch.py", "/.git/config", "/.git/HEAD",
                 "/.env", "/.claude/settings.json", "/LeadLock_Cost_Tracker.xlsx"]:
        st, _, _ = site_get(path)
        if st not in (403, 404):
            exposed.append(f"{path} -> {st}")
    add(S, "FAIL" if exposed else "PASS", "Private files not served by the website",
        "; ".join(exposed) if exposed else "all 11 private paths return 404")
    st, _, hdrs = site_get("/", follow=False)
    loc = hdrs.get("Location", "") or hdrs.get("location", "")
    add(S, "PASS" if st in (301, 302, 307, 308) and loc.startswith("https://") else "FAIL", "HTTP redirects to HTTPS",
        f"{st} -> {loc[:40]}")
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection(("www." + DOMAIN, 443), timeout=15) as sock:
            with ctx.wrap_socket(sock, server_hostname="www." + DOMAIN) as ss:
                exp = dt.datetime.strptime(ss.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=dt.timezone.utc)
        days = (exp - NOW).days
        add(S, "PASS" if days > 14 else ("WARN" if days > 3 else "FAIL"), "HTTPS certificate", f"valid {days} more days")
    except Exception as e:
        add(S, "FAIL", "HTTPS certificate", str(e)[:80])
    st, html, _ = site_get("/")
    form_ok = st == 200 and re.search(r"turnstile", html, re.I) and re.search(r'type="checkbox"', html) \
        and re.search(r"consent", html, re.I)
    add(S, "PASS" if form_ok else "FAIL", "Website form has consent checkbox + bot check (Turnstile)",
        "present" if form_ok else "missing on the home page")

    # Secrets: live key values must not appear in the repo, the live site, or AI-Business text files.
    vals = secret_values()
    leaks = set()
    try:
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n")
    except Exception:
        tracked = []
    pattern_hits = set()
    for rel in filter(None, tracked):
        p = ROOT / rel
        try:
            if p.stat().st_size > 3_000_000:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, val in vals.items():
            if val in text:
                leaks.add(f"{name} key in repo file {rel}")
        if any(re.search(pt, text) for pt in KEY_PATTERNS):
            pattern_hits.add(rel)
    _, privacy, _ = site_get("/privacy")
    for name, val in vals.items():
        if val in html or val in privacy:
            leaks.add(f"{name} key on the live website")
    scanned = 0
    for p in AI_BUSINESS.rglob("*"):
        parts = {x.lower() for x in p.parts}
        if {".git", "node_modules", "__pycache__", "tracker_backups"} & parts or not p.is_file() \
                or p.suffix.lower() not in TEXT_EXT:
            continue
        try:
            if p.stat().st_size > 3_000_000:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned += 1
        for name, val in vals.items():
            if val in text:
                leaks.add(f"{name} key in {p.relative_to(AI_BUSINESS)}")
    add(S, "FAIL" if leaks else "PASS", "No live key in repo, website or AI-Business files",
        "; ".join(sorted(leaks)) + " (rotate that key, then delete the copy)" if leaks
        else f"{len(vals)} keys checked against {len(tracked)} repo files, the site and {scanned} local text files")
    add(S, "FAIL" if pattern_hits else "PASS", "No key-shaped text in the repo",
        ", ".join(sorted(pattern_hits)) if pattern_hits else "none")

    # Key scopes.
    rs = vals.get("resend")
    st, data = v.resend_whoami(rs) if rs else (0, {})
    add(S, "PASS" if st == 200 and data.get("restricted") else "FAIL", "Resend key is sending-only",
        "ok" if st == 200 and data.get("restricted") else "key has full access or failed: replace it with a Sending-access key")
    at = vals.get("airtable")
    st, data = v.call("https://api.airtable.com/v0/meta/bases", headers={"Authorization": f"Bearer {at}"})
    nb = len(data.get("bases", [])) if st == 200 else -1
    add(S, "PASS" if nb == 1 else "FAIL", "Airtable token reaches only the LeadLock base", f"{nb} base(s)")

    # Make.
    st, d = make(f"/hooks?teamId={TEAM}")
    hooks = d.get("hooks", []) if st == 200 else None
    if hooks is None:
        add(S, "FAIL", "Make webhooks", "could not list")
    else:
        extra = [f"{h['name']} ({h['id']})" for h in hooks if h["id"] not in EXPECTED_HOOKS and not h.get("gone")]
        missing = EXPECTED_HOOKS - {h["id"] for h in hooks}
        off = [h["name"] for h in hooks if h["id"] in EXPECTED_HOOKS and not h.get("enabled")]
        prob = (["unexpected: " + ", ".join(extra)] if extra else []) + \
               ([f"missing ids {sorted(missing)}"] if missing else []) + (["disabled: " + ", ".join(off)] if off else [])
        add(S, "FAIL" if prob else "PASS", "Only the expected Make webhooks exist", "; ".join(prob) or f"{len(hooks)} hooks, all expected")
    not_conf, drift = [], []
    for sid, (name, fname, _) in SCENARIOS.items():
        bp = cached(f"bp{sid}", lambda sid=sid: blueprint(sid))
        if bp is None:
            drift.append(f"{name}: could not read")
            continue
        if not bp.get("metadata", {}).get("scenario", {}).get("confidential"):
            not_conf.append(name)
        local = BLUEPRINTS / fname
        if local.exists():
            if fingerprint(bp["flow"]) != fingerprint(json.loads(local.read_text(encoding="utf-8"))["flow"]):
                drift.append(name)
    add(S, "FAIL" if not_conf else "PASS", "Every scenario has 'Data is confidential' on",
        ", ".join(not_conf) or "all 11")
    add(S, "FAIL" if drift else "PASS", "Deployed scenarios match the reviewed code",
        ("changed in Make outside the reviewed code: " + ", ".join(drift)) if drift else "all 11 identical (filters, mappings, gates)")

    # Twilio.
    sid, hdr = twilio_hdr()
    cl = cached("clients", clients) or []
    st, d = v.call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/IncomingPhoneNumbers.json", headers=hdr)
    hook_urls = {}
    for hid in (3141020, 3141150):
        hst, hd = make(f"/hooks/{hid}")
        hook_urls[hid] = hd.get("hook", {}).get("url") if hst == 200 else None
    wrong = []
    for n in d.get("incoming_phone_numbers", []) if st == 200 else []:
        for field, hid, what in (("sms_url", 3141020, "texts"), ("voice_url", 3141150, "calls")):
            url = n.get(field) or ""
            base, _, query = url.partition("?")
            if base != hook_urls[hid]:
                wrong.append(f"{mask(n['phone_number'])} {what} go elsewhere")
            elif "token=" not in query:   # S5/S7 reject calls without this shared token
                wrong.append(f"{mask(n['phone_number'])} {what} webhook has no secret token")
    add(S, "FAIL" if wrong or st != 200 else "PASS", "Twilio numbers point only at LeadLock (S5 texts, S7 calls)",
        "; ".join(wrong) if wrong else f"{len(d.get('incoming_phone_numbers', []))} number(s) ok")
    st, d = v.call("https://voice.twilio.com/v1/DialingPermissions/Countries?LowRiskNumbersEnabled=true&PageSize=300", headers=hdr)
    countries = {c["iso_code"] for c in d.get("content", [])} if st == 200 else None
    add(S, "PASS" if countries is not None and countries <= {"US", "CA"} else "FAIL", "Outbound calls limited to US/Canada",
        ", ".join(sorted(countries)) if countries is not None else "could not read")
    st, d = v.call(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Usage/Triggers.json", headers=hdr)
    trig = [t for t in d.get("usage_triggers", []) if t["usage_category"] == "totalprice"] if st == 200 else []
    add(S, "PASS" if trig else "FAIL", "Twilio daily spending alarm",
        f"{trig[0]['friendly_name']}" if trig else "missing: someone could run up charges unnoticed")

    # Per-client isolation and consent.
    by_rec = {c["id"]: c["fields"] for c in cl}
    req = ("business_name", "twilio_from", "owner_phone", "from_email", "form_hosts", "timezone", "daily_cap")
    bad_cfg = []
    for c in cl:
        f = c["fields"]
        if not f.get("active") or f.get("client_id") == "leadlock-health":
            continue
        miss = [k for k in req if not f.get(k)]
        if miss:
            bad_cfg.append(f"{f.get('client_id')}: {', '.join(miss)} blank")
    add(S, "FAIL" if bad_cfg else "PASS", "Active clients fully configured (incl. form_hosts allow-list, daily cap)",
        "; ".join(bad_cfg) if bad_cfg else f"{sum(1 for c in cl if c['fields'].get('active'))} active row(s) ok")
    leads = cached("leads", recent_leads) or []
    cross, inactive = [], []
    for r in leads:
        f = r["fields"]
        links = f.get("client") or []
        owner = by_rec.get(links[0]) if len(links) == 1 else None
        if len(links) != 1 or not owner or owner.get("client_id") != f.get("client_id"):
            cross.append(f"lead {r['id']} linked to {len(links)} client(s) / wrong client")
            continue
        if f.get("twilio_from") and f.get("twilio_from") != owner.get("twilio_from"):
            cross.append(f"lead {r['id']} used another client's number")
        if f.get("business_name") and f.get("business_name") != owner.get("business_name"):
            cross.append(f"lead {r['id']} used another client's name")
        if (not owner.get("active") and not str(f.get("client_id", "")).startswith("test-")
                and (ts(r.get("createdTime")) or NOW) >= NOW - dt.timedelta(hours=24)):
            inactive.append(f.get("client_id"))
    add(S, "FAIL" if cross else "PASS", "Each lead belongs to exactly one client (no cross-client data)",
        "; ".join(cross[:5]) if cross else f"{len(leads)} lead(s) in 72 h checked")
    add(S, "FAIL" if inactive else "PASS", "No leads processed for switched-off clients",
        ", ".join(sorted(set(inactive))) if inactive else "ok")

    msgs = cached("msgs", lambda: twilio_messages(client_numbers(cl))) or []
    out = [x for x in msgs if str(x.get("direction", "")).startswith("outbound")]
    allowed = set(TEST_PHONES)
    for c in cl:
        for k in ("owner_phone", "forward_phone"):
            if c["fields"].get(k):
                allowed.add(c["fields"][k])
    consented = {r["fields"].get("phone") for r in leads if r["fields"].get("sms_ok") == "true"}
    unknown = sorted({x["to"] for x in out} - allowed - consented)
    lookups = 0
    still = []
    for num in unknown:
        if lookups >= 5:
            still.append(num)
            continue
        lookups += 1
        rows = airtable_all("Leads", f"AND({{phone}}='{num}',{{sms_ok}}='true')", ["phone"]) or []
        if not rows:
            still.append(num)
    add(S, "FAIL" if still else "PASS", "Texts only to consented leads, owners or test numbers",
        "no consent on file for " + ", ".join(mask(n) for n in still) if still else f"{len(out)} outbound text(s) ok")
    opted = airtable_all("Leads", "{status}='Opted Out'", ["phone"]) or []
    opted_nums = {r["fields"].get("phone") for r in opted if r["fields"].get("phone")}
    after = {}
    for x in out:
        if x["to"] in opted_nums:
            after[x["to"]] = after.get(x["to"], 0) + 1
    over = [n for n, k in after.items() if k > 1]
    add(S, "FAIL" if over else "PASS", "Nobody texted after opting out (STOP)",
        "more than the one confirmation to " + ", ".join(mask(n) for n in over) if over
        else f"{len(opted_nums)} opted-out number(s), none texted again")

    # Email domain.
    def txt(name):
        try:
            st, d = v.call(f"https://dns.google/resolve?name={name}&type=TXT")
        except Exception:
            return []
        return [a.get("data", "") for a in d.get("Answer", [])] if st == 200 and isinstance(d, dict) else []
    spf = [t for t in txt(DOMAIN) if "v=spf1" in t]
    dmarc = [t for t in txt("_dmarc." + DOMAIN) if "v=DMARC1" in t]
    add(S, "PASS" if spf and dmarc else "FAIL", "Email domain has SPF + DMARC (stops spoofing)",
        ("SPF ok" if spf else "SPF missing") + ", " + (re.search(r"p=\w+", dmarc[0]).group(0) if dmarc else "DMARC missing"))


def fingerprint(flow):
    """Modules, filters and mappings in order: changes if anyone edits a scenario in Make."""
    out = []

    def walk(fl):
        for m_ in fl:
            out.append([m_.get("module"), m_.get("filter"), m_.get("mapper"), m_.get("parameters", {}).get("key")])
            for r in m_.get("routes") or []:
                walk(r.get("flow", []))
            if isinstance(m_.get("onerror"), list):
                walk(m_["onerror"])
    walk(flow)
    return json.dumps(out, sort_keys=True)


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["ops", "security", "all"])
    a = ap.parse_args()
    v.os.environ.setdefault("AIRTABLE_BASE_ID", BASE_ID)
    if a.what in ("ops", "all"):
        ops()
    if a.what in ("security", "all"):
        security()
    fails = [r for r in results if r[1] == "FAIL"]
    warns = [r for r in results if r[1] == "WARN"]
    summary = (f"{len(results) - len(fails) - len(warns)} PASS, {len(warns)} WARN, {len(fails)} FAIL")
    print(f"\n{summary}")
    REPORTS.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d")
    lines = [f"# LeadLock daily watch ({a.what}) - {dt.datetime.now():%Y-%m-%d %H:%M}", "", f"**{summary}**", "",
             "| Section | Result | Check | Detail |", "|---|---|---|---|"]
    lines += [f"| {s} | {l} | {c} | {d.replace('|', '/')} |" for s, l, c, d in results]
    (REPORTS / f"watch-{stamp}-{a.what}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Report saved: {REPORTS / f'watch-{stamp}-{a.what}.md'}")
    if fails:
        print("FAIL: " + "; ".join(f"{c}" for _, _, c, _ in fails))
        sys.exit(1)
    print("PASS: everything checked is automated, healthy and secure" + (" (see WARN lines)" if warns else ""))


if __name__ == "__main__":
    main()
