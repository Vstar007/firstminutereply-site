"""Generate the LeadLock Make.com scenario blueprints (S1-S6).

Run:  python automation/leadlock/build_blueprints.py
Output: automation/leadlock/blueprints/*.json (import each in Make: Scenarios > ... > Import Blueprint)

The blueprints use only Make's built-in apps (Webhooks, HTTP, JSON, Router, Iterator,
Tools, Data store). Every external call (Claude, Twilio, Resend, Airtable, Turnstile)
goes through the HTTP app, and every secret is read at run time from the
`fmr_config` data store record "main". No secret is ever written into a blueprint.

The script also validates its output: unique module ids, balanced {{ }} mappings, and
every `N.field` reference pointing at a module that runs earlier on the same path.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "blueprints"

MODEL = "claude-sonnet-5-5"
ANTHROPIC_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

AIRTABLE = "https://api.airtable.com/v0/{{CFG.airtable_base_id}}"

# Trade profile (Clients fields read by S3's prompt). A blank field uses this HVAC and plumbing
# wording, so existing clients behave exactly as before. No ; or " inside (IML argument rules).
TRADE_DEFAULTS = {
    "urgent_signals": ("no heat in freezing weather, no cooling in extreme heat, an active leak or flooding, "
                       "a sewage backup or no water"),
    "soon_signals": "a unit not working right, a slow leak or a water heater problem",
    "job_examples": "AC Repair, Water Heater Leak, Furnace Replacement or Drain Clog",
    "safety_rule": "none beyond the gas and carbon monoxide rule above.",
}
TRADE_MAX = {"urgent_signals": 400, "soon_signals": 300, "job_examples": 160, "safety_rule": 300}


# --------------------------------------------------------------------------- IML helpers
def S(expr: str) -> str:
    """Sanitize text for safe use inside raw JSON bodies and messages.

    Control characters, backslashes and < > become spaces; double quotes become '.
    Regexes use \\x escapes so no literal quote/backslash appears in the formula.
    """
    return (
        "replace(replace(" + expr + r';"/[\x00-\x1F\x7F\x5C\x3C\x3E]+/g";space);"/\x22/g";' + "\"'\")"
    )


def cut(expr: str, n: int) -> str:
    return f"substring({expr};0;{n})"


def unsign(expr: str) -> str:
    """Drop a sign-off the AI added at the very end (e.g. ' - FirstMinuteReply').

    LeadLock appends ' - <business>. Reply STOP to opt out.' itself, so an AI sign-off
    would show the name twice. Only a spaced dash followed by plain words at the end is
    removed; phone numbers like 301-2546 have no spaces around the dash and are kept.
    """
    return ("replace(" + expr
            + r';"/\s+[\x2D–—]+\s*[A-Za-z][A-Za-z \x26\x27.,]{0,59}\s*$/";emptystring)')


def undash(expr: str) -> str:
    """Safety net for the copy rule (no em or en dashes in anything a customer reads):
    turn any dash the AI still wrote into a comma. Hyphens (301-2546, follow-up) are kept."""
    return "replace(" + expr + r';"/\s*[–—]+\s*/g";", ")'


def m(expr: str) -> str:
    return "{{" + expr + "}}"


def cond(a: str, op: str, b: str = "") -> dict:
    c = {"a": a, "o": op}
    if op not in ("exist", "notexist"):
        c["b"] = b
    return c


def filt(name: str, *and_groups: list[dict]) -> dict:
    """Filter = OR of AND-groups."""
    return {"name": name, "conditions": [list(g) for g in and_groups]}


def load(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


def fill(template: str, values: dict[str, str]) -> str:
    def rep(mo):
        key = mo.group(1)
        if key not in values:
            raise KeyError(f"no value for <<{key}>>")
        return values[key]

    return re.sub(r"<<(\w+)>>", rep, template)


def twilio_auth(cfg) -> tuple[str, str]:
    """Twilio REST auth with a revocable API key (not the account's main Auth Token)."""
    return (m(f"{cfg}.twilio_api_key"), m(f"{cfg}.twilio_api_secret"))


def jstr(text: str) -> str:
    """JSON-escape literal text for a raw JSON body, keeping {{ }} mappings intact."""
    return json.dumps(text, ensure_ascii=False)[1:-1]


# --------------------------------------------------------------------------- builder
class Blueprint:
    def __init__(self, name: str, cfg_first: bool = False):
        self.name = name
        self._id = 0
        self.cfg_first = cfg_first

    def nid(self) -> int:
        self._id += 1
        return self._id

    # Every module dict gets an id, version and a designer position later.
    def mod(self, module, version, mapper=None, parameters=None, *, label=None,
            filter=None, onerror=None, routes=None):
        d = {"id": self.nid(), "module": module, "version": version,
             "parameters": parameters or {}, "mapper": mapper}
        meta = {"designer": {"x": 0, "y": 0}}
        if label:
            meta["designer"]["name"] = label
        d["metadata"] = meta
        if filter:
            d["filter"] = filter
        if onerror:
            d["onerror"] = onerror
        if routes is not None:
            d["routes"] = [{"flow": r} for r in routes]
        return d

    # ---- module shortcuts
    def webhook(self, label):
        return self.mod("gateway:CustomWebHook", 1, None,
                        {"hook": None, "maxResults": 1}, label=label)

    def config(self):
        return self.mod("datastore:GetRecord", 1, {"key": "main", "returnWrapped": False},
                        {"datastore": None}, label="Load fmr_config")

    def setvars(self, label, variables: dict[str, str], **kw):
        return self.mod("util:SetVariables", 1, {
            "variables": [{"name": k, "value": v} for k, v in variables.items()]},
            label=label, **kw)   # lifetime defaults to "one cycle"; Make's schema has no "scope" field

    def http(self, label, url, method="get", *, headers=None, qs=None, json_body=None,
             form=None, basic=None, timeout="", **kw):
        # Only fields Make's runtime accepts: no empty timeout/cert/auth strings (Make rejects
        # them when the scenario starts, even though the module validator lets them through).
        mp = {
            "url": url, "serializeUrl": False, "method": method,
            "headers": [{"name": k, "value": v} for k, v in (headers or {}).items()],
            "qs": [{"name": k, "value": v} for k, v in (qs or {}).items()],
            "parseResponse": True, "shareCookies": False, "rejectUnauthorized": True,
            "followRedirect": True, "useQuerystring": False, "gzip": True,
            "useMtls": False, "followAllRedirects": False,
        }
        if timeout:
            mp["timeout"] = int(timeout)
        if basic:
            mp["authUser"], mp["authPass"] = basic
        if json_body is not None:
            mp.update(bodyType="raw", contentType="application/json", data=json_body)
        elif form is not None:
            # Make's http v3 name for form fields is "formFields"; "fields" is dropped as unknown.
            mp.update(bodyType="x_www_form_urlencoded",
                      formFields=[{"key": k, "value": v} for k, v in form.items()])
        else:
            mp["bodyType"] = ""
        return self.mod("http:ActionSendData", 3, mp,
                        {"handleErrors": True, "useNewZLibDeCompress": True}, label=label, **kw)

    def router(self, label, routes):
        return self.mod("builtin:BasicRouter", 1, None, label=label, routes=routes)

    def ignore(self):
        return self.mod("builtin:Ignore", 1, None)

    def resume(self, outputs: dict):
        return self.mod("builtin:Resume", 1, outputs)

    def parse_json(self, label, json_expr, **kw):
        return self.mod("json:ParseJSON", 1, {"json": json_expr}, {"type": ""}, label=label, **kw)

    def iterator(self, label, array_expr, **kw):
        return self.mod("builtin:BasicFeeder", 1, {"array": array_expr}, label=label, **kw)

    def respond(self, label, body, content_type):
        return self.mod("gateway:WebhookRespond", 1, {
            "status": 200, "body": body,
            "headers": [{"key": "Content-Type", "value": content_type}]}, label=label)

    # ---- service shortcuts
    def airtable(self, label, method, path, cfg, *, qs=None, body=None, **kw):
        return self.http(label, AIRTABLE.replace("CFG", str(cfg)) + path, method,
                         headers={"Authorization": f"Bearer {m(f'{cfg}.airtable_token')}"},
                         qs=qs, json_body=body, **kw)

    def twilio(self, label, cfg, resource, form, **kw):
        return self.http(label,
                         "https://api.twilio.com/2010-04-01/Accounts/"
                         + m(f"{cfg}.twilio_sid") + f"/{resource}.json",
                         "post", form=form, basic=twilio_auth(cfg), **kw)

    def resend(self, label, cfg, *, to, to_name, from_email, from_name, reply_to,
               subject, text, html, **kw):
        """Send one email through Resend (POST /emails). to_name is kept for call-site symmetry;
        the recipient is the bare address so a name with '<' or ',' can't break the field."""
        body = (
            '{"from":"\\"' + from_name + '\\" <' + from_email + '>",'   # quoted display name
            '"to":["' + to + '"],'
            '"reply_to":"' + reply_to + '",'
            '"subject":"' + subject + '",'
            '"text":"' + text + '",'
            '"html":"' + html + '"}'
        )
        return self.http(label, "https://api.resend.com/emails", "post",
                         headers={"Authorization": f"Bearer {m(f'{cfg}.resend_key')}"},
                         json_body=body, **kw)

    def alert(self, cfg, scenario, step, detail, *, email="", phone="", client=""):
        """POST to S6 (error alert). Used inside error handlers and fallback routes."""
        body = (
            '{"auth":"' + m(f"{cfg}.internal_key") + '","scenario":"' + scenario
            + '","step":"' + step + '","detail":"' + jstr(detail) + '","lead_email":"'
            + email + '","lead_phone":"' + phone + '","client_id":"' + client + '"}'
        )
        return self.http(f"Alert S6: {step}", m(f"{cfg}.error_alert_url"), "post",
                         json_body=body, timeout="10")

    def on_fail(self, cfg, scenario, step, **who):
        """Error handler: report to S6, then park the run and retry it automatically.

        Break stores the run as an incomplete execution (scenario setting dlq=true) and
        retries the failed module 3 times, 15 minutes apart, so a brief Twilio/Resend/
        Airtable outage delays the message instead of losing it.
        """
        return [self.alert(cfg, scenario, step,
                           f"{step} failed; Make will retry it automatically up to 3 times", **who),
                self.retry()]

    def retry(self):
        return self.mod("builtin:Break", 1, {"retry": True, "count": 3, "interval": 15})

    def claude(self, label, cfg, system, user, schema, max_tokens=1500):
        body = (
            '{"model":"' + MODEL + '","max_tokens":' + str(max_tokens) + ','
            '"fallbacks":"default",'
            '"output_config":{"effort":"low","format":{"type":"json_schema","schema":'
            + json.dumps(schema, separators=(",", ":")) + ' } },'
            '"system":"' + jstr(system) + '",'
            '"messages":[{"role":"user","content":"' + jstr(user) + '"}]}'
        )
        return self.http(label, "https://api.anthropic.com/v1/messages", "post",
                         headers={"x-api-key": m(f"{cfg}.anthropic_key"),
                                  "anthropic-version": ANTHROPIC_VERSION,
                                  "anthropic-beta": FALLBACK_BETA},
                         json_body=body, timeout="40",
                         onerror=[self.resume({"statusCode": "0", "data": ""})])

    def protect(self, flow, retry=True):
        """Instant scenarios answer a live lead, so no web call may fail without a plan.
        Any web call that has no error handler gets one:
        - an "Alert S6: ..." call -> Ignore, so a failed alert never blocks the lead's message;
        - any other call -> report to S6, then park the run and retry it (on_fail)."""
        cfg = next((d["id"] for d in flow if d["module"] == "datastore:GetRecord"), None)
        scen = self.name.split(" - ")[0].replace("LeadLock ", "")

        def walk(mods):
            for d in mods:
                if d["module"] == "http:ActionSendData" and not d.get("onerror"):
                    label = d["metadata"]["designer"].get("name", "web call")
                    if label.startswith("Alert S6"):
                        d["onerror"] = [self.ignore()]
                    elif retry:   # scheduled scenarios simply run again next time
                        step = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
                        d["onerror"] = self.on_fail(cfg, scen, step)
                for r in d.get("routes", []):
                    walk(r["flow"])
        if cfg is not None:
            walk(flow)

    def build(self, flow, instant=True, sequential=False):
        self.protect(flow, retry=instant)
        place(flow, 0, 0)
        return {
            "name": self.name,
            "flow": flow,
            "metadata": {
                "instant": instant,
                "version": 1,
                # maxErrors 10: Make switches a scenario off after this many errors in a row
                # (default 3 is too twitchy for a 24/7 system; S11 watches for it).
                # dlq: "Allow storing of incomplete executions", needed by the Break retries.
                "scenario": {"roundtrips": 1, "maxErrors": 10, "autoCommit": True,
                             "autoCommitTriggerLast": True, "sequential": sequential,
                             # "Data is confidential": Make keeps no lead data or secrets in
                             # execution logs (on since go-live, step 6.3).
                             "confidential": True, "dataloss": False, "dlq": True,
                             "freshVariables": False},
                "designer": {"orphans": []},
            },
        }


def place(flow, x, y):
    """Lay modules out left-to-right, router routes stacked vertically."""
    for d in flow:
        d["metadata"]["designer"]["x"], d["metadata"]["designer"]["y"] = x, y
        for i, h in enumerate(d.get("onerror", [])):
            h["metadata"]["designer"]["x"], h["metadata"]["designer"]["y"] = x + 300 * i, y + 200
        if "routes" in d:
            for i, r in enumerate(d["routes"]):
                place(r["flow"], x + 300, y + 400 * i)
        x += 300


# --------------------------------------------------------------------------- shared pieces
STOP_FOOTER = ". Reply STOP to opt out."


def ai_checks(p: int) -> tuple[dict, dict]:
    """Post-checks on AI output (route filter to send it, and its inverse)."""
    sms, email = f"{{{{{p}.sms_message}}}}", f"{{{{{p}.email_body}}}}"
    length = f"{{{{length({p}.sms_message)}}}}"
    ok = filt("AI text passes checks",
              [cond(length, "number:greater", "0"), cond(length, "number:less", "321"),
               cond(sms, "text:notcontain:ci", "http"), cond(sms, "text:notcontain:ci", "www."),
               cond(email, "text:notcontain:ci", "http"), cond(email, "text:notcontain:ci", "www.")])
    bad = filt("AI text fails checks",
               [cond(length, "number:equal", "0")], [cond(length, "number:greater", "320")],
               [cond(sms, "text:contain:ci", "http")], [cond(sms, "text:contain:ci", "www.")],
               [cond(email, "text:contain:ci", "http")], [cond(email, "text:contain:ci", "www.")])
    return ok, bad


def claude_ok(c: int) -> tuple[dict, dict]:
    ok = filt("Claude answered",
              [cond(m(f"{c}.statusCode"), "number:equal", "200"),
               cond(m(f"{c}.data.stop_reason"), "text:equal", "end_turn")])
    bad = filt("Claude failed",
               [cond(m(f"{c}.statusCode"), "number:notequal", "200")],
               [cond(m(f"{c}.data.stop_reason"), "text:notequal", "end_turn")])
    return ok, bad


def ai_text(c: int) -> str:
    return m(f"first(map({c}.data.content;\"text\";\"type\";\"text\"))")


def email_html(business: str, body: str, phone: str) -> str:
    html = load("templates/email.html").strip()
    return jstr(html.replace("{{BUSINESS}}", "\x00B").replace("{{BODY}}", "\x00C")
                .replace("{{PHONE}}", "\x00P")).replace("\\u0000B", business) \
        .replace("\\u0000C", body).replace("\\u0000P", phone)


# --------------------------------------------------------------------------- S1 / S2 intake
def intake(name, fb: bool, live: dict | None = None):
    """S1 (website), S2 (Facebook test webhook) or, with `live`, one client's real Facebook Page.

    live = {"client_id": ..., "consent_text": ...}: the trigger is Facebook Lead Ads "New Lead"
    (instant; the deploy script fills in its webhook), fields come from the Instant Form, and the
    client is fixed because the Page belongs to one client. Consent is "true" only when the form
    returned a custom-disclaimer (SMS consent checkbox) response.
    """
    b = Blueprint(name)
    CFG = 2
    f = {  # payload field names
        "client": "client_id", "name": "full_name" if fb else "name",
        "phone": "phone_number" if fb else "phone", "email": "email",
        "zip": "zip_code" if fb else "zip", "service": "service_needed" if fb else "service",
        "message": "details" if fb else "message", "company": "company" if fb else "business",
    }
    if live:
        trig = b.mod("facebook-lead-ads:NewLeadMultiple", 2, None, {"__IMTHOOK__": None},
                     label="Facebook lead (" + live["client_id"] + ")")
    else:
        trig = b.webhook("Facebook lead (swap for Watch Leads)" if fb else "Website form")
    cfg = b.config()
    clean = b.setvars("Clean input", {
        "client_id": m(r"replace(lower(trim(1." + f["client"] + r'));"/[^a-z0-9-]/g";emptystring)'),
        "name": m(S(cut("trim(1." + f["name"] + ")", 80))),
        "email": m(cut(r"replace(lower(trim(1." + f["email"] + r'));"/[^a-z0-9@._+-]/g";emptystring)', 120)),
        "digits": m(cut(r"replace(1." + f["phone"] + r';"/\D/g";emptystring)', 15)),
        "zip": m(cut(r"replace(1." + f["zip"] + r';"/\D/g";emptystring)', 5)),
        "service": m(S(cut("1." + f["service"], 160))),
        "message": m(S(cut("1." + f["message"], 1000))),
        "company": m(S(cut("1." + f["company"], 80))),
        "consent": m(S(cut("lower(toString(1.consent))", 5))),
        "consent_text": m(S(cut("1.consent_text", 400))),
        "campaign": m(S(cut("1.campaign", 80))),
        "honeypot": m(cut("1.companyWebsite", 50)) if not fb else "",
        "token": m(S(cut("1.turnstile_token", 2048))) if not fb else "",
    })
    if live:
        v = {x["name"]: x for x in clean["mapper"]["variables"]}
        v["client_id"]["value"] = live["client_id"]
        v["name"]["value"] = m(S(cut("trim(first(1.data.full_name))", 80)))
        v["email"]["value"] = m(cut(r'replace(lower(trim(first(1.data.email)));"/[^a-z0-9@._+-]/g";emptystring)', 120))
        v["digits"]["value"] = m(cut(r'replace(first(1.data.phone_number);"/\D/g";emptystring)', 15))
        v["zip"]["value"] = ""
        v["service"]["value"] = ""
        v["message"]["value"] = ""
        v["company"]["value"] = m(S(cut("first(1.data.company_name)", 80)))
        v["consent"]["value"] = m('if(length(keys(1.customDisclaimerResponses)) > 0; "true"; "false")')
        v["consent_text"]["value"] = live["consent_text"]
        v["campaign"]["value"] = m(S(cut('ifempty(1.campaignName; "facebook_form")', 80)))
    gate = [cond(m("3.client_id"), "exist"), cond(m("3.email"), "exist")]
    if fb and not live:
        gate.append(cond(m("1.auth"), "text:equal", m(f"{CFG}.internal_key")))
    elif not fb:
        gate.append(cond(m("3.honeypot"), "notexist"))
        gate.append(cond(m("3.token"), "exist"))
    phone = b.setvars("Normalize phone", {
        "phone": "+1" + m("if(length(3.digits) = 11; substring(3.digits;1;11); 3.digits)"),
        "dedupe_key": m("3.client_id") + "|" + m("3.digits") + "|" + m("3.email"),
    }, filter=filt("Passes honeypot / required fields" if not fb else
                                      "Has email" if live else "Authorized test payload",
                   gate))
    flow = [trig, cfg, clean, phone]
    # Client first: its row decides the Turnstile secret, allowed hostnames and daily cap.
    client = b.airtable("Find active client", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({client_id}='" + m("3.client_id") + "',{active})",
        "maxRecords": "1"})
    C = client["id"]
    cf = lambda fld: f"{C}.data.records[1].fields.{fld}"  # noqa: E731
    found = cond(m(f"length({C}.data.records)"), "number:greater", "0")
    flow.append(client)
    dup_gate = [found]
    if not fb:
        ts = b.http("Verify Turnstile", "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                    "post", json_body='{"secret":"' + m(f"ifempty({cf('turnstile_secret')};{CFG}.turnstile_secret)")
                    + '","response":"' + m("3.token") + '"}', timeout="10",
                    filter=filt("Client found", [found]))
        flow.append(ts)
        T = ts["id"]
        hosts = "," + m(r"replace(lower(" + cf("form_hosts") + r');"/\s/g";emptystring)') + ","
        dup_gate += [cond(m(f"{T}.data.success"), "text:equal", "true"),
                     cond(hosts, "text:contain", "," + m(f"lower({T}.data.hostname)") + ",")]
    # Claim the lead in the fmr_dedupe data store before anything slow happens. "overwrite: false"
    # makes the second identical submit (double-click, refresh) fail, and Ignore drops it quietly.
    # The Airtable check below still catches repeats across a 10-minute bucket edge. S10 clears
    # the claims daily. S1/S2 run sequentially, so two claims can't race.
    claim = b.mod("datastore:AddRecord", 1, {
        "key": m("4.dedupe_key") + "|" + m('formatDate(now;"YYYYMMDDHH")') + m('floor(formatDate(now;"m") / 10)'),
        "overwrite": False, "data": {"at": m("now")}}, {"datastore": None},
        label="Claim lead (stops double submits)",
        filter=filt("Human, on an allowed website" if not fb else "Client found", dup_gate),
        onerror=[b.ignore()])
    flow.append(claim)
    dup = b.airtable("Check duplicate (10 min)", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({dedupe_key}='" + m("4.dedupe_key")
                           + "',DATETIME_DIFF(NOW(),CREATED_TIME(),'minutes')<10)",
        "maxRecords": "1"})
    D = dup["id"]
    cap = b.airtable("Count today's leads (daily cap)", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({client_id}='" + m("3.client_id") + "',IS_SAME(CREATED_TIME(),TODAY(),'day'))",
        "fields[]": "client_id", "pageSize": "100"},
        filter=filt("Not a duplicate", [cond(m(f"length({D}.data.records)"), "number:equal", "0")]))
    K = cap["id"]
    flow += [dup, cap]
    today = m(f"length({K}.data.records)")
    limit = m(f"ifempty({cf('daily_cap')};50)")
    under = cond(today, "number:less", limit)
    who = {"email": m("3.email"), "phone": m("4.phone"), "client": m("3.client_id")}

    def forward(label, phone_expr, sms_ok, **kw):
        fields = {
            "auth": m(f"{CFG}.internal_key"),
            "client_record_id": m(f"{C}.data.records[1].id"),
            "client_id": m("3.client_id"), "name": m("3.name"), "email": m("3.email"),
            "phone": phone_expr, "sms_ok": sms_ok, "consent_text": m("3.consent_text"),
            "company": m("3.company"), "service": m("3.service"), "message": m("3.message"),
            "zip": m("3.zip"), "source": "facebook_ad" if fb else "website",
            "campaign": m("3.campaign"), "dedupe_key": m("4.dedupe_key"), "received_at": m("now"),
        }
        body = "{" + ",".join(f'"{k}":"{v}"' for k, v in fields.items()) + "}"
        return b.http(label, m(f"{CFG}.process_lead_url"), "post", json_body=body,
                      timeout="15", onerror=b.on_fail(CFG, "S1" if not fb else "S2", "handoff_to_S3", **who), **kw)

    pattern = r"^\+1[2-9]\d{9}$"
    lookup = b.http("Twilio Lookup (mobile?)",
                    "https://lookups.twilio.com/v2/PhoneNumbers/" + m("4.phone"), "get",
                    qs={"Fields": "line_type_intelligence"},
                    basic=twilio_auth(CFG), timeout="10",
                    filter=filt("Under daily cap, phone looks valid",
                                [under, cond(m("4.phone"), "text:pattern", pattern)]))
    lookup["onerror"] = [b.resume({"statusCode": "0", "data": ""})]
    L = lookup["id"]
    sms_good = [cond(m(f"{L}.data.valid"), "text:equal", "true"),
                cond(m(f"{L}.data.line_type_intelligence.type"), "text:notequal", "landline"),
                cond(m("3.consent"), "text:equal", "true")]
    sms_bad = filt("Can't text this lead",
                   [cond(m(f"{L}.data.valid"), "text:notequal", "true")],
                   [cond(m(f"{L}.data.line_type_intelligence.type"), "text:equal", "landline")],
                   [cond(m("3.consent"), "text:notequal", "true")])
    after_lookup = b.router("SMS allowed?", [
        [forward("Send to S3 (SMS ok)", m("4.phone"), "true",
                 filter=filt("Mobile + consent", sms_good))],
        [forward("Send to S3 (email only)", m("4.phone"), "false", filter=sms_bad)],
    ])
    route_bad_phone = forward("Send to S3 (bad phone, email only)", "", "false",
                              filter=filt("Under daily cap, phone invalid",
                                          [under, cond(m("4.phone"), "text:notpattern", pattern)]))
    over = filt("Over the daily cap", [cond(today, "number:greaterorequal", limit)])
    cap_alert = b.alert(CFG, "S1" if not fb else "S2", "daily_cap_reached",
                        "Client hit its daily lead cap; this lead got email only (no SMS) - check for a "
                        "spam flood, or raise daily_cap in Clients", **who)
    cap_alert["filter"] = over
    route_over = [cap_alert, forward("Send to S3 (over cap, email only)", m("4.phone"), "false")]
    flow.append(b.router("Cap and phone", [[lookup, after_lookup], [route_bad_phone], route_over]))
    return b.build(flow, sequential=True)   # one submission at a time, so the claim can't race


# --------------------------------------------------------------------------- S3 process lead
def process_lead():
    b = Blueprint("LeadLock S3 - Process Lead")
    CFG = 2
    trig = b.webhook("Lead from S1/S2 (internal)")
    cfg = b.config()
    client = b.airtable("Get client", "get", "/Clients/" + m("1.client_record_id"), CFG,
                        filter=filt("Authorized internal call", [
                            cond(m("1.auth"), "text:equal", m(f"{CFG}.internal_key")),
                            cond(m("1.client_record_id"), "text:pattern", r"^rec[A-Za-z0-9]{14}$")]))
    K = client["id"]
    cf = lambda f: f"{K}.data.fields.{f}"  # noqa: E731
    ctx = b.setvars("Client context", {
        "business": m(S(cut(f"ifempty({cf('business_name')};\"our team\")", 80))),
        "trade": m(S(cut(f"ifempty({cf('trade')};\"home services\")", 60))),
        "city": m(S(cut(f"ifempty({cf('city')};\"your area\")", 60))),
        "booking_phone": m(S(cut(cf("booking_phone"), 30))),
        "promise": m(S(cut(f"ifempty({cf('response_promise')};\"shortly\")", 60))),
        "owner_phone": m(S(cut(cf("owner_phone"), 20))),
        # On-call routing: outside business_hours ("7-18", the client's local hours) the new-lead
        # text and urgent call go to oncall_phone. Either field blank = always owner_phone.
        "alert_phone": m(S(cut(
            f"if(length({cf('oncall_phone')}) = 0; {cf('owner_phone')}; "
            f"if(length({cf('business_hours')}) = 0; {cf('owner_phone')}; "
            f"if(parseNumber(formatDate(now;\"H\";ifempty({cf('timezone')};\"America/Chicago\"));\".\") < "
            f"parseNumber(first(split({cf('business_hours')};\"-\"));\".\"); {cf('oncall_phone')}; "
            f"if(parseNumber(formatDate(now;\"H\";ifempty({cf('timezone')};\"America/Chicago\"));\".\") >= "
            f"parseNumber(last(split({cf('business_hours')};\"-\"));\".\"); {cf('oncall_phone')}; "
            f"{cf('owner_phone')}))))", 20))),
        "owner_email": m(S(cut(cf("owner_email"), 120))),
        "twilio_from": m(S(cut(cf("twilio_from"), 20))),
        "from_email": m(S(cut(cf("from_email"), 120))),
        "timezone": m(S(cut(f"ifempty({cf('timezone')};\"America/Chicago\")", 40))),
        "first_name": m(S(cut("first(split(1.name;space))", 40))),
        # Trade profile: blank fields keep the HVAC and plumbing wording (TRADE_DEFAULTS).
        **{k: m(S(cut(f"ifempty({cf(k)};\"{v}\")", TRADE_MAX[k]))) for k, v in TRADE_DEFAULTS.items()},
    })
    X = ctx["id"]
    system = fill(load("prompts/initial-system.txt"), {
        "business_name": m(f"{X}.business"), "trade": m(f"{X}.trade"), "city": m(f"{X}.city"),
        "booking_phone": m(f"{X}.booking_phone"), "response_promise": m(f"{X}.promise"),
        **{k: m(f"{X}.{k}") for k in TRADE_DEFAULTS}})
    user = fill(load("prompts/initial-user.txt"), {
        "name": m("1.name"), "service": m("1.service"),
        "message": m("1.company") + " " + m("1.message"), "zip": m("1.zip"),
        "source": m("1.source"), "campaign": m("1.campaign")})
    schemas = json.loads(load("prompts/schemas.json"))
    ai = b.claude("Claude: score + write", CFG, system, user, schemas["initial"])
    A = ai["id"]

    who = {"email": m("1.email"), "phone": m("1.phone"), "client": m("1.client_id")}

    def send_chain(V, with_alert=None):
        sms_text = m(f"{V}.sms") + " - " + m(f"{X}.business") + STOP_FOOTER
        html = email_html(m(f"{X}.business"), m(f"{V}.email_body"), m(f"{X}.booking_phone"))
        owner_sms = ("NEW LEAD (" + m(f"{V}.score") + "/100 " + m(f"{V}.urgency") + ") "
                     + m("1.name") + " " + m("1.phone") + " | " + m(f"{V}.service_type")
                     + " | ZIP " + m("1.zip") + " | " + m(f"{V}.summary")
                     + " | Reply 1=booked 2=no answer 3=not a fit")
        owner_email_text = ("New lead for " + m(f"{X}.business") + ". " + m("1.name") + ", phone "
                            + m("1.phone") + ", email " + m("1.email") + ", ZIP " + m("1.zip")
                            + ". Job: " + m(f"{V}.service_type") + ". Score " + m(f"{V}.score")
                            + "/100, " + m(f"{V}.urgency") + ". " + m(f"{V}.summary")
                            + " Hit reply to email the lead. Text 1 (booked), 2 (no answer) or 3"
                            " (not a fit) to your FirstMinuteReply number to log it.")
        lead_fields = {
            "name": m("1.name"), "phone": m("1.phone"), "email": m("1.email"),
            "service": m("1.service"), "message": m("1.message"), "zip": m("1.zip"),
            "source": m("1.source"), "campaign": m("1.campaign"), "client_id": m("1.client_id"),
            "business_name": m(f"{X}.business"), "twilio_from": m(f"{X}.twilio_from"),
            "owner_phone": m(f"{X}.owner_phone"), "owner_email": m(f"{X}.owner_email"),
            "from_email": m(f"{X}.from_email"), "booking_phone": m(f"{X}.booking_phone"),
            "timezone": m(f"{X}.timezone"), "status": "Contacted",
            "urgency": m(f"{V}.urgency"), "service_type": m(f"{V}.service_type"),
            "contractor_summary": m(f"{V}.summary"), "sms_text": sms_text,
            "email_subject": m(f"{V}.email_subject"), "ai_used": m(f"{V}.ai_used"),
            "sms_ok": m("1.sms_ok"), "consent_text": m("1.consent_text"),
            "consent_at": m("now"), "dedupe_key": m("1.dedupe_key"),
            # Speed tracking (ADR-003): received_at is stamped by S1/S2; the first text and email
            # routes run before this logging route, so logged_at is just after the reply went out.
            "received_at": m("1.received_at"), "logged_at": m("now"),
            "followup_enabled": m(cf("followup_enabled")),
        }
        rec = ",".join(f'"{k}":"{v}"' for k, v in lead_fields.items())
        rec += ',"lead_score":' + m(f"{V}.score") + ',"follow_up_count":0'
        rec += ',"client":["' + m("1.client_record_id") + '"]'
        routes = []
        if with_alert:
            routes.append([with_alert])
        routes += [
            [b.twilio("SMS to lead", CFG, "Messages",
                      {"To": m("1.phone"), "From": m(f"{X}.twilio_from"), "Body": sms_text},
                      filter=filt("Lead can get SMS", [cond(m("1.sms_ok"), "text:equal", "true")]),
                      onerror=b.on_fail(CFG, "S3", "lead_sms", **who))],
            [b.resend("Email to lead", CFG, to=m("1.email"), to_name=m("1.name"),
                        from_email=m(f"{X}.from_email"), from_name=m(f"{X}.business"),
                        reply_to=m(f"{X}.owner_email"), subject=m(f"{V}.email_subject"),
                        text=m(f"{V}.email_body"), html=html,
                        filter=filt("Lead has email", [cond(m("1.email"), "exist")]),
                        onerror=b.on_fail(CFG, "S3", "lead_email", **who))],
            [b.twilio("SMS to contractor", CFG, "Messages",
                      {"To": m(f"{X}.alert_phone"), "From": m(f"{X}.twilio_from"), "Body": owner_sms},
                      filter=filt("Contractor phone set", [cond(m(f"{X}.alert_phone"), "exist")]),
                      onerror=b.on_fail(CFG, "S3", "contractor_sms", **who))],
            # Email copy of the alert. Covers the weeks before a client's texting registration is
            # approved (texts from their number can't go out yet) and any Twilio outage.
            [b.resend("Email to contractor", CFG, to=m(f"{X}.owner_email"), to_name=m(f"{X}.business"),
                      from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply",
                      reply_to=m(f"ifempty(1.email;{X}.owner_email)"),
                      subject="New lead: " + m("1.name") + " (" + m(f"{V}.score") + "/100 "
                              + m(f"{V}.urgency") + ")",
                      text=owner_email_text, html=owner_email_text,
                      filter=filt("Contractor email set, not the health check",
                                  [cond(m(f"{X}.owner_email"), "exist"),
                                   cond(m("1.client_id"), "text:notequal", "leadlock-health")]),
                      onerror=b.on_fail(CFG, "S3", "contractor_email", **who))],
            [b.twilio("Urgent call to contractor", CFG, "Calls",
                      {"To": m(f"{X}.alert_phone"), "From": m(f"{X}.twilio_from"),
                       "Twiml": "<Response><Say>Urgent new lead for " + m(f"{X}.business") + ". "
                                + m("1.name") + ". " + m(f"{V}.service_type")
                                + ". Check your text messages now.</Say></Response>"},
                      filter=filt("Score over 75 and urgent calls on",
                                  [cond(m(f"{V}.score"), "number:greater", "75"),
                                   cond(m(cf("urgent_call")), "text:equal", "true")]),
                      onerror=b.on_fail(CFG, "S3", "urgent_call", **who))],
            [b.airtable("Log lead to Airtable", "post", "/Leads", CFG,
                        body='{"typecast":true,"records":[{"fields":{' + rec + '}}]}',
                        onerror=b.on_fail(CFG, "S3", "airtable_log", **who))],
        ]
        return b.router("Send + notify + log", routes)

    def fallback_vars(filter):
        return b.setvars("Template (no AI)", {
            "sms": "Hi " + m(f"{X}.first_name") + ", thanks for contacting " + m(f"{X}.business")
                   + "! We got your request and will call you " + m(f"{X}.promise")
                   + ". Need us sooner? Call " + m(f"{X}.booking_phone"),
            "email_subject": m(f"{X}.business") + ": we got your request",
            "email_body": "Hi " + m(f"{X}.first_name") + ", thank you for reaching out to "
                          + m(f"{X}.business") + ". We received your request about: "
                          + m("1.service") + ". A member of our team will call you "
                          + m(f"{X}.promise") + ". If it is urgent, call us at "
                          + m(f"{X}.booking_phone") + ".",
            "summary": "AI unavailable - template sent. Request: " + m("1.service") + " "
                       + m(cut("1.message", 120)),
            "score": "50", "urgency": "MEDIUM", "service_type": m(cut("1.service", 40)),
            "ai_used": "false",
        }, filter=filter)

    ok, bad = claude_ok(A)
    parse = b.parse_json("Parse AI JSON", ai_text(A), filter=ok,
                         onerror=[b.resume({"sms_message": ""})])
    P = parse["id"]
    good_ai, bad_ai = ai_checks(P)
    ai_vars = b.setvars("AI messages", {
        "sms": m(S(undash(unsign(cut(f"{P}.sms_message", 240))))),
        "email_subject": m(S(undash(cut(f"{P}.email_subject", 80)))),
        "email_body": m(S(undash(cut(f"{P}.email_body", 1200)))),
        "summary": m(S(cut(f"{P}.contractor_summary", 300))),
        "score": m(f"{P}.lead_score"), "urgency": m(f"{P}.urgency"),
        "service_type": m(S(cut(f"{P}.service_type", 40))), "ai_used": "true",
    }, filter=good_ai)
    route_ai = [parse, b.router("AI output safe?", [
        [ai_vars, send_chain(ai_vars["id"])],
        (lambda v: [v, send_chain(v["id"], b.alert(CFG, "S3", "ai_output_rejected",
                                                    "AI text failed safety checks; template sent", **who))])(
            fallback_vars(bad_ai)),
    ])]
    fv = fallback_vars(bad)
    route_fail = [fv, send_chain(fv["id"], b.alert(CFG, "S3", "claude_failed",
                                                   "Claude call failed; template sent", **who))]
    flow = [trig, cfg, client, ctx, ai, b.router("Claude ok?", [route_ai, route_fail])]
    return b.build(flow)


# --------------------------------------------------------------------------- S4 follow-up
def followup():
    b = Blueprint("LeadLock S4 - 24h Follow-up (schedule: every 3 h)")
    CFG = 1
    cfg = b.config()
    search = b.airtable("Leads due for follow-up", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({status}='Contacted',{follow_up_count}=0,{followup_enabled}='true',"
                           "DATETIME_DIFF(NOW(),CREATED_TIME(),'hours')>=24,"
                           "DATETIME_DIFF(NOW(),CREATED_TIME(),'hours')<72)",
        "pageSize": "50"})
    it = b.iterator("Each lead", m(f"{search['id']}.data.records"))
    I = it["id"]
    lf = lambda f: f"{I}.fields.{f}"  # noqa: E731
    hour = m(f"formatDate(now;\"H\";ifempty({lf('timezone')};\"America/Chicago\"))")
    ctx = b.setvars("Lead context", {
        "business": m(S(cut(lf("business_name"), 80))),
        "booking_phone": m(S(cut(lf("booking_phone"), 30))),
        "first_name": m(S(cut(f"first(split({lf('name')};space))", 40))),
    }, filter=filt("Outside quiet hours (8am-9pm lead time)",
                   [cond(hour, "number:greater", "7"), cond(hour, "number:less", "21")]))
    X = ctx["id"]
    who = {"email": m(lf("email")), "phone": m(lf("phone")), "client": m(lf("client_id"))}
    claim = b.airtable("Claim lead (prevents double send)", "patch", "/Leads/" + m(f"{I}.id"), CFG,
                       body='{"fields":{"status":"Followed Up","follow_up_count":1,'
                            '"followed_up_at":"' + m("now") + '"}}',
                       onerror=b.on_fail(CFG, "S4", "claim", **who))
    system = fill(load("prompts/followup-system.txt"), {
        "business_name": m(f"{X}.business"), "booking_phone": m(f"{X}.booking_phone")})
    user = fill(load("prompts/followup-user.txt"), {
        "name": m(lf("name")), "service": m(lf("service")), "service_type": m(lf("service_type"))})
    ai = b.claude("Claude: follow-up", CFG, system, user,
                  json.loads(load("prompts/schemas.json"))["followup"], max_tokens=1000)
    A = ai["id"]

    def send(V, with_alert=None):
        sms_text = m(f"{V}.sms") + " - " + m(f"{X}.business") + STOP_FOOTER
        html = email_html(m(f"{X}.business"), m(f"{V}.email_body"), m(f"{X}.booking_phone"))
        routes = [[with_alert]] if with_alert else []
        routes += [
            [b.twilio("Follow-up SMS", CFG, "Messages",
                      {"To": m(lf("phone")), "From": m(lf("twilio_from")), "Body": sms_text},
                      filter=filt("Lead can get SMS", [cond(m(lf("sms_ok")), "text:equal", "true")]),
                      onerror=b.on_fail(CFG, "S4", "followup_sms", **who))],
            [b.resend("Follow-up email", CFG, to=m(lf("email")), to_name=m(lf("name")),
                        from_email=m(lf("from_email")), from_name=m(f"{X}.business"),
                        reply_to=m(lf("owner_email")), subject=m(f"{V}.email_subject"),
                        text=m(f"{V}.email_body"), html=html,
                        filter=filt("Lead has email", [cond(m(lf("email")), "exist")]),
                        onerror=b.on_fail(CFG, "S4", "followup_email", **who))],
        ]
        return b.router("Send follow-up", routes)

    def template(filter):
        return b.setvars("Template (no AI)", {
            "sms": "Hi " + m(f"{X}.first_name") + ", just checking in from " + m(f"{X}.business")
                   + " about your request. Still need help? Reply YES or call "
                   + m(f"{X}.booking_phone"),
            "email_subject": m(f"{X}.business") + ": still need help?",
            "email_body": "Hi " + m(f"{X}.first_name") + ", we wanted to check in about your "
                          "request. If you still need help, reply to this email or call us at "
                          + m(f"{X}.booking_phone") + ".",
        }, filter=filter)

    ok, bad = claude_ok(A)
    parse = b.parse_json("Parse AI JSON", ai_text(A), filter=ok,
                         onerror=[b.resume({"sms_message": ""})])
    P = parse["id"]
    good_ai, bad_ai = ai_checks(P)
    ai_vars = b.setvars("AI follow-up", {
        "sms": m(S(undash(unsign(cut(f"{P}.sms_message", 220))))),
        "email_subject": m(S(undash(cut(f"{P}.email_subject", 80)))),
        "email_body": m(S(undash(cut(f"{P}.email_body", 800)))),
    }, filter=good_ai)
    t1 = template(bad_ai)
    t2 = template(bad)
    flow = [cfg, search, it, ctx, claim, ai, b.router("Claude ok?", [
        [parse, b.router("AI output safe?", [
            [ai_vars, send(ai_vars["id"])],
            [t1, send(t1["id"], b.alert(CFG, "S4", "ai_output_rejected",
                                        "AI follow-up failed checks; template sent", **who))],
        ])],
        [t2, send(t2["id"], b.alert(CFG, "S4", "claude_failed",
                                    "Claude follow-up failed; template sent", **who))],
    ])]
    return b.build(flow, instant=False)


# --------------------------------------------------------------------------- S5 replies
def replies():
    """Incoming texts: lead replies (Replied / Opted Out + forward) and contractor reply codes."""
    b = Blueprint("LeadLock S5 - Inbound SMS Replies + Contractor Codes")
    CFG = 2
    trig = b.webhook("Twilio incoming SMS")
    cfg = b.config()
    v = b.setvars("Clean reply", {
        "from": "+" + m(r'replace(1.From;"/\D/g";emptystring)'),
        "to": "+" + m(r'replace(1.To;"/\D/g";emptystring)'),
        "body": m(S(cut("1.Body", 600))),
        "word": m(r'lower(replace(1.Body;"/[^A-Za-z]/g";emptystring))'),
        "code": m(r'substring(replace(1.Body;"/\D/g";emptystring);0;1)'),
        "last4": m(r'substring(replace(1.Body;"/\D/g";emptystring);1;5)'),
        "digits": m(r'substring(replace(1.Body;"/\D/g";emptystring);0;15)'),
    }, filter=filt("Request is from Twilio (secret token)",
                   [cond(m("1.token"), "text:equal", m(f"{CFG}.twilio_inbound_token"))]))
    # Active clients only: a switched-off client sharing this number must never receive a code.
    client = b.airtable("Find client by number", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({twilio_from}='" + m("3.to") + "',{active})", "maxRecords": "1"})
    C = client["id"]
    crec = f"{C}.data.records[1]"
    has_client = cond(m(f"length({C}.data.records)"), "number:greater", "0")
    is_owner = cond(m("3.from"), "text:equal", m(f"{crec}.fields.owner_phone"))
    stop = r"^(stop|stopall|unsubscribe|cancel|end|quit|revoke|optout)$"

    # ---------------- contractor reply codes
    def owner_sms(label, body, flt=None):
        return b.twilio(label, CFG, "Messages",
                        {"To": m("3.from"), "From": m("3.to"), "Body": body},
                        filter=flt, onerror=[b.ignore()])

    def apply_code(find):
        L = find["id"]
        rec = f"{L}.data.records[1]"
        got = cond(m(f"length({L}.data.records)"), "number:greater", "0")

        def code(c):
            return cond(m("3.code"), "text:equal", c)

        def patch(label, fields, c):
            return b.airtable(
                label, "patch", "/Leads/" + m(f"{rec}.id"), CFG,
                body='{"typecast":true,"fields":{' + fields + ',"contractor_note_at":"' + m("now") + '"}}',
                filter=filt(label, [got, code(c)]),
                onerror=b.on_fail(CFG, "S5", "contractor_code", phone=m("3.from")))

        who = m(f"{rec}.fields.name") + " (" + m(f"{rec}.fields.phone") + ")"
        return b.router("Apply code", [
            [patch("Code 1: Booked", '"status":"Booked","contractor_note":"Booked"', "1")],
            [patch("Code 2: called, no answer", '"contractor_note":"Called, no answer"', "2")],
            [patch("Code 3: not a fit", '"status":"Dead","contractor_note":"Not a fit"', "3")],
            [owner_sms("Confirm to contractor", "Updated " + who + ". 1=booked 2=no answer 3=not a fit.",
                       filt("Lead found", [got]))],
            [owner_sms("Lead not found", "FirstMinuteReply could not find that lead. Reply with the code and the last 4 "
                                         "digits of the lead's phone, e.g. 1 0142.",
                       filt("No lead found", [cond(m(f"length({L}.data.records)"), "number:equal", "0")]))],
        ])

    not_oncall = cond(m("3.word"), "text:notpattern", "^oncall")
    code_ok = cond(m("3.code"), "text:pattern", "^[123]$")
    by_last4 = b.airtable("Find lead by last 4 digits", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({client_id}='" + m(f"{crec}.fields.client_id") + "',RIGHT({phone},4)='"
                           + m("3.last4") + "')",
        "sort[0][field]": "created_at", "sort[0][direction]": "desc", "maxRecords": "1"},
        filter=filt("Code + last 4 digits", [not_oncall, code_ok, cond(m("3.last4"), "text:pattern", r"^\d{4}$")]))
    latest = b.airtable("Find latest open lead", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({client_id}='" + m(f"{crec}.fields.client_id")
                           + "',OR({status}='Contacted',{status}='Followed Up',{status}='Replied'))",
        "sort[0][field]": "created_at", "sort[0][direction]": "desc", "maxRecords": "1"},
        filter=filt("Code only", [not_oncall, code_ok, cond(m("3.last4"), "notexist")]))
    # Routers can't carry a filter, so the contractor branch starts with a tiny step that does.
    # On-call: the owner texts ONCALL 719 555 0123 (or ONCALL OFF). S3 sends after-hours alerts there.
    def oncall_routes():
        new_phone = "+1" + m("if(length(3.digits) = 11; substring(3.digits;1;11); 3.digits)")
        valid = cond(m("3.digits"), "text:pattern", r"^1?[2-9]\d{9}$")
        hours = m(f"ifempty({crec}.fields.business_hours;\"not set yet, ask FirstMinuteReply to set them\")")

        def set_oncall(label, value, flt):
            return b.airtable(label, "patch", "/Clients/" + m(f"{crec}.id"), CFG,
                              body='{"fields":{"oncall_phone":' + value + '}}', filter=flt,
                              onerror=b.on_fail(CFG, "S5", "oncall_update", phone=m("3.from")))
        on = filt("ONCALL + number", [cond(m("3.word"), "text:equal", "oncall"), valid])
        off = filt("ONCALL OFF", [cond(m("3.word"), "text:equal", "oncalloff")])
        return [
            [set_oncall("Set on-call phone", '"' + new_phone + '"', on),
             owner_sms("Confirm on-call", "On-call phone is now " + new_phone + ". New-lead alerts go there "
                       "outside your business hours (" + hours + "). Text ONCALL OFF to send them all to you.")],
            [set_oncall("Clear on-call phone", "null", off),
             owner_sms("Confirm on-call off", "On-call is off. All new-lead alerts come to this phone.")],
            [owner_sms("Explain on-call", "To set the on-call phone, text ONCALL and the 10-digit number, "
                       "e.g. ONCALL 719 555 0123. Text ONCALL OFF to turn it off.",
                       filt("ONCALL, no valid number",
                            [cond(m("3.word"), "text:equal", "oncall"),
                             cond(m("3.digits"), "text:notpattern", r"^1?[2-9]\d{9}$")],
                            [cond(m("3.word"), "text:pattern", "^oncall"),
                             cond(m("3.word"), "text:notequal", "oncall"),
                             cond(m("3.word"), "text:notequal", "oncalloff")]))],
        ]

    enter_owner = b.setvars("Contractor texted", {"mode": "contractor"},
                            filter=filt("Sender is the contractor", [has_client, is_owner]))
    contractor_router = b.router("Contractor command", [
        [by_last4, apply_code(by_last4)],
        [latest, apply_code(latest)],
        [owner_sms("Explain the codes",
                   "FirstMinuteReply codes: reply 1 = booked, 2 = called/no answer, 3 = not a fit. It applies to your "
                   "newest open lead; add the last 4 digits of a lead's phone to pick one, e.g. 1 0142. "
                   "After-hours alerts: ONCALL and a phone number, or ONCALL OFF.",
                   filt("Not a code", [not_oncall, cond(m("3.code"), "text:notpattern", "^[123]$")]))],
        *oncall_routes(),
    ])

    # ---------------- lead replies
    lead = b.airtable("Find lead by phone", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({phone}='" + m("3.from") + "',{twilio_from}='" + m("3.to") + "')",
        "sort[0][field]": "created_at", "sort[0][direction]": "desc", "maxRecords": "1"},
        filter=filt("Sender is not the contractor",
                    [cond(m("3.from"), "text:notequal", m(f"{crec}.fields.owner_phone"))]))
    Ld = lead["id"]
    found = cond(m(f"length({Ld}.data.records)"), "number:greater", "0")
    none = cond(m(f"length({Ld}.data.records)"), "number:equal", "0")
    rec = f"{Ld}.data.records[1]"
    status = m(f"{rec}.fields.status")

    def patch(label, fields, flt):
        return b.airtable(label, "patch", "/Leads/" + m(f"{rec}.id"), CFG,
                          body='{"fields":{' + fields + '}}', filter=flt,
                          onerror=b.on_fail(CFG, "S5", "update_lead", phone=m("3.from")))

    reply_fields = '"last_reply":"' + m("3.body") + '","replied_at":"' + m("now") + '"'
    fwd = ("Reply from " + m(f"{rec}.fields.name") + " (" + m("3.from") + "): " + m("3.body")
           + " | Reply 1=booked 2=no answer 3=not a fit + last 4 of their phone")
    lead_routes = [
        [patch("Mark Opted Out", '"status":"Opted Out",' + reply_fields,
               filt("Lead sent STOP", [found, cond(m("3.word"), "text:pattern", stop)]))],
        [patch("Mark Replied", '"status":"Replied",' + reply_fields,
               filt("Lead replied (was waiting)", [found, cond(m("3.word"), "text:notpattern", stop),
                                                   cond(status, "text:pattern", "^(Contacted|Followed Up)$")]))],
        [patch("Save reply", reply_fields,
               filt("Lead replied (already handled)", [found, cond(m("3.word"), "text:notpattern", stop),
                                                       cond(status, "text:notpattern", "^(Contacted|Followed Up)$")]))],
        [b.twilio("Forward reply to contractor", CFG, "Messages",
                  {"To": m(f"{rec}.fields.owner_phone"), "From": m("3.to"), "Body": fwd},
                  filter=filt("Lead found", [found, cond(m("3.word"), "text:notpattern", stop)]),
                  onerror=b.on_fail(CFG, "S5", "forward_reply", phone=m("3.from")))],
        [b.twilio("Forward unknown text to contractor", CFG, "Messages",
                  {"To": m(f"{crec}.fields.owner_phone"), "From": m("3.to"),
                   "Body": "Text from unknown number " + m("3.from") + ": " + m("3.body")},
                  filter=filt("Unknown sender, client known",
                              [none, has_client, cond(m("3.word"), "text:notpattern", stop)]),
                  onerror=b.on_fail(CFG, "S5", "forward_unknown", phone=m("3.from")))],
    ]
    top = b.router("Who texted?", [
        [enter_owner, contractor_router],
        [lead, b.router("What kind of reply?", lead_routes)],
        [b.respond("Reply to Twilio", "<Response></Response>", "text/xml")],
    ])
    return b.build([trig, cfg, v, client, top])


# --------------------------------------------------------------------------- S7 missed-call text-back
def missed_call():
    """Calls to the contractor's Twilio number ring their phone; if nobody answers, text the caller.

    One webhook handles both Twilio requests: the incoming call (answered with <Dial>) and the
    <Dial> action callback (DialCallStatus present), which Twilio sends to the same URL.
    """
    b = Blueprint("LeadLock S7 - Missed-Call Text-Back")
    CFG = 2
    trig = b.webhook("Twilio incoming call")
    cfg = b.config()
    v = b.setvars("Clean call", {
        "from": "+" + m(r'replace(1.From;"/\D/g";emptystring)'),
        "to": "+" + m(r'replace(1.To;"/\D/g";emptystring)'),
        "status": m(r'lower(replace(1.DialCallStatus;"/[^A-Za-z-]/g";emptystring))'),
        "stage": m(r'lower(replace(1.stage;"/[^A-Za-z]/g";emptystring))'),
        "bridged": m(r'lower(replace(1.DialBridged;"/[^A-Za-z]/g";emptystring))'),
        "digits": m(r'replace(1.Digits;"/\D/g";emptystring)'),
    }, filter=filt("Request is from Twilio (secret token)",
                   [cond(m("1.token"), "text:equal", m(f"{CFG}.twilio_inbound_token"))]))
    client = b.airtable("Find client by number", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({twilio_from}='" + m("3.to") + "',{active})", "maxRecords": "1"})
    C = client["id"]

    def cf(fld):
        return f"{C}.data.records[1].fields.{fld}"

    has_client = cond(m(f"length({C}.data.records)"), "number:greater", "0")
    no_client = cond(m(f"length({C}.data.records)"), "number:equal", "0")
    missed_re = "^(no-answer|busy|failed)$"
    # Call screening. A phone's voicemail, or a tap on Decline, "answers" a forwarded call, so Twilio
    # would report it as answered and the caller would never get the text. The forwarded leg first
    # hears "press 1 to take it" (stage=screen). Only a 1 (stage=accept) connects the call; anything
    # else hangs up that leg, the caller is never bridged (DialBridged=false) and it counts as missed.
    base = m(f"{CFG}.missed_call_url") + "?token=" + m(f"{CFG}.twilio_inbound_token") + "&amp;stage="
    is_stage = lambda st: cond(m("3.stage"), "text:equal", st)  # noqa: E731
    no_stage = cond(m("3.stage"), "notexist")
    missed_groups = ([has_client, is_stage("after"), cond(m("3.status"), "text:pattern", missed_re)],
                     [has_client, is_stage("after"), cond(m("3.bridged"), "text:equal", "false")])
    dial = b.respond("Ring the contractor",
                     '<Response><Dial timeout="20" action="' + base + 'after"><Number url="' + base + 'screen">'
                     + m(f"ifempty({cf('forward_phone')};{cf('owner_phone')})") + "</Number></Dial></Response>",
                     "text/xml")
    # Spam gate, on FirstMinuteReply's own line only: the caller presses a key before the phone rings.
    # Robocalls don't, so they get no ring, no text and no lead (the Twilio call log keeps the number).
    # Never on client lines: a homeowner with an emergency must ring straight through. Twilio calls the
    # action URL only after a key press, and any key counts, so a mis-press still connects.
    own_line = m(cf("client_id"))
    new_call = [has_client, no_stage, cond(m("3.status"), "notexist")]
    ask = '<Gather numDigits="1" timeout="6" action="' + base + 'caller"><Say>'
    gate = b.respond("Own line: ask the caller to press 1",
                     "<Response>" + ask + "Thanks for calling First Minute Reply. Press 1 to be connected.</Say></Gather>"
                     + ask + "Please press 1 to be connected.</Say></Gather><Hangup/></Response>", "text/xml")
    gate["filter"] = filt("New call to our own line", new_call + [cond(own_line, "text:equal", "firstminutereply")])
    dial["filter"] = filt("Client line, or our caller pressed a key",
                          new_call + [cond(own_line, "text:notequal", "firstminutereply")],
                          [has_client, is_stage("caller")])
    screen = b.respond("Ask the contractor to press 1",
                       '<Response><Gather numDigits="1" timeout="8" action="' + base + 'accept">'
                       "<Say>New call from your business line. Press 1 to take it.</Say></Gather><Hangup/></Response>",
                       "text/xml")
    screen["filter"] = filt("Forwarded leg answered (screen it)", [is_stage("screen")])
    connect = b.respond("Pressed 1: connect", "<Response></Response>", "text/xml")
    connect["filter"] = filt("Contractor pressed 1", [is_stage("accept"), cond(m("3.digits"), "text:equal", "1")])
    reject = b.respond("No 1: hang up that leg", "<Response><Hangup/></Response>", "text/xml")
    reject["filter"] = filt("Contractor did not press 1", [is_stage("accept"), cond(m("3.digits"), "text:notequal", "1")])
    goodbye = b.respond("Tell the caller we will text",
                        "<Response><Say>Sorry we missed your call. If you are on a cell phone, we will text you "
                        "right away.</Say></Response>",
                        "text/xml")
    goodbye["filter"] = filt("Nobody answered", *missed_groups)
    done = b.respond("Call ended", "<Response></Response>", "text/xml")
    done["filter"] = filt("Answered, or not a LeadLock number",
                          [is_stage("after"), cond(m("3.status"), "text:notpattern", missed_re),
                           cond(m("3.bridged"), "text:notequal", "false")],
                          [no_client, no_stage])
    biz = m(S(cut(f"ifempty({cf('business_name')};\"our team\")", 80)))
    # Only an earlier missed-call text counts: a caller who filled in the form today and then
    # calls still gets the text-back, and the contractor still gets the MISSED CALL alert.
    recent = b.airtable("Already texted this caller today?", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({phone}='" + m("3.from") + "',{twilio_from}='" + m("3.to")
                           + "',{source}='missed_call',DATETIME_DIFF(NOW(),CREATED_TIME(),'hours')<24)",
        "fields[]": "phone", "maxRecords": "1"},
        filter=filt("Nobody answered", *missed_groups))
    R = recent["id"]
    lookup = b.http("Twilio Lookup (mobile?)",
                    "https://lookups.twilio.com/v2/PhoneNumbers/" + m("3.from"), "get",
                    qs={"Fields": "line_type_intelligence"}, basic=twilio_auth(CFG), timeout="10",
                    filter=filt("First missed call in 24h",
                                [cond(m(f"length({R}.data.records)"), "number:equal", "0")]))
    lookup["onerror"] = [b.resume({"statusCode": "0", "data": ""})]
    L = lookup["id"]
    mobile_ok = b.setvars("Mobile caller", {"ok": "yes"}, filter=filt("Caller has a mobile", [
        cond(m(f"{L}.data.valid"), "text:equal", "true"),
        cond(m(f"{L}.data.line_type_intelligence.type"), "text:notequal", "landline")]))
    text_back = ("Hi, this is " + biz + ". Sorry we missed your call! What can we help you with? "
                 "Reply here and we will get right back to you. Reply STOP to opt out.")
    who = {"phone": m("3.from"), "client": m(cf("client_id"))}
    lead_base = (
        '"name":"Missed caller","phone":"' + m("3.from") + '","source":"missed_call",'
        '"service":"Missed phone call","client_id":"' + m(cf("client_id")) + '",'
        '"client":["' + m(f"{C}.data.records[1].id") + '"],"business_name":"' + biz + '",'
        '"twilio_from":"' + m("3.to") + '","owner_phone":"' + m(cf("owner_phone")) + '",'
        '"owner_email":"' + m(cf("owner_email")) + '","from_email":"' + m(cf("from_email")) + '",'
        '"booking_phone":"' + m(cf("booking_phone")) + '","timezone":"' + m(cf("timezone")) + '",'
        '"status":"Contacted","ai_used":"false",'
        '"received_at":"' + m("now") + '","logged_at":"' + m("now") + '","follow_up_count":1'
    )
    lead_fields = (lead_base + ',"sms_text":"' + text_back + '","sms_ok":"true",'
                   '"consent_text":"Caller phoned the business; one reply text","consent_at":"' + m("now") + '"')
    # Twilio accepting a text is not the same as the caller getting it: some internet (VoIP) numbers
    # refuse it seconds later (error 30006). So wait, read the real result, then tell the contractor
    # the truth. A failed send doesn't stop this route: the contractor must still hear about the call.
    send = b.twilio("Text the caller", CFG, "Messages",
                    {"To": m("3.from"), "From": m("3.to"), "Body": text_back},
                    onerror=[b.alert(CFG, "S7", "text_back",
                                     "text_back failed; the contractor was told to call this person", **who),
                             b.resume({"statusCode": "0", "data": ""})])
    wait = b.mod("util:FunctionSleep", 1, {"duration": 10}, label="Wait 10s for delivery")
    check = b.http("Was the text delivered?",
                   "https://api.twilio.com/2010-04-01/Accounts/" + m(f"{CFG}.twilio_sid") + "/Messages/"
                   + m(f"{send['id']}.data.sid") + ".json", "get", basic=twilio_auth(CFG), timeout="10",
                   onerror=[b.resume({"statusCode": "0", "data": ""})])
    sid, state = f"{send['id']}.data.sid", f"{check['id']}.data.status"
    result = b.setvars("Text result", {"text": m(
        f'if(ifempty({sid};"none") = "none"; "failed"; if({state} = "delivered"; "delivered"; '
        f'if({state} = "undelivered"; "failed"; if({state} = "failed"; "failed"; "sent"))))')})
    Rs = f"{result['id']}.text"
    tell = b.twilio("Tell the contractor", CFG, "Messages",
                    {"To": m(cf("owner_phone")), "From": m("3.to"),
                     "Body": "MISSED CALL from " + m("3.from") + ". "
                             + m(f'if({Rs} = "failed"; "Our text did NOT go through. Call them now."; '
                                 f'if({Rs} = "delivered"; "We texted them back. Call them, or watch for their reply here."; '
                                 f'"We sent them a text, delivery not confirmed yet. Call them to be safe."))')
                             + " Reply 1=booked 2=no answer 3=not a fit + last 4 of their phone"},
                    onerror=b.on_fail(CFG, "S7", "notify_contractor", **who))
    find = b.airtable("Find the lead just logged", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({phone}='" + m("3.from") + "',{client_id}='" + m(cf("client_id"))
                           + "',{source}='missed_call')",
        "sort[0][field]": "created_at", "sort[0][direction]": "desc", "maxRecords": "1"},
        filter=filt("Text did not go through", [cond(m(Rs), "text:equal", "failed")]))
    F = f"{find['id']}.data.records"
    note = b.airtable("Note: text not delivered", "patch", "/Leads/" + m(f"{F}[1].id"), CFG,
                      body='{"fields":{"contractor_note":"Text not delivered. Call them."}}',
                      filter=filt("Lead found", [cond(m(f"length({F})"), "number:greater", "0")]))
    # Logged first, so a caller who rings again during the wait isn't texted twice.
    after = b.router("Log + text back + notify", [
        [b.airtable("Log lead to Airtable", "post", "/Leads", CFG,
                    body='{"typecast":true,"records":[{"fields":{' + lead_fields + '}}]}',
                    onerror=b.on_fail(CFG, "S7", "airtable_log", **who))],
        [send, wait, check, result, tell, find, note],
    ])
    # Landlines (and numbers Twilio can't look up) are never texted, but the contractor must still
    # hear about the call, or it is lost. sms_ok stays false: no text was sent.
    line = f"{L}.data.line_type_intelligence.type"
    not_mobile = b.setvars("Not a mobile", {
        "why": m(f'if({line} = "landline"; "a landline, so we could not text them"; '
                 '"a number we could not text")')},
        filter=filt("Caller can't be texted", [cond(m(line), "text:equal", "landline")],
                    [cond(m(f"{L}.data.valid"), "notexist")],
                    [cond(m(f"{L}.data.valid"), "text:notequal", "true")]))
    no_text = b.router("Log + tell the contractor", [
        [b.airtable("Log landline call to Airtable", "post", "/Leads", CFG,
                    body='{"typecast":true,"records":[{"fields":{' + lead_base
                         + ',"sms_ok":"false","contractor_note":"Not texted. Call them."}}]}',
                    onerror=b.on_fail(CFG, "S7", "airtable_log", **who))],
        [b.twilio("Tell the contractor: call them", CFG, "Messages",
                  {"To": m(cf("owner_phone")), "From": m("3.to"),
                   "Body": "MISSED CALL from " + m("3.from") + ". It is " + m(f"{not_mobile['id']}.why")
                           + ". Call them now. Reply 1=booked 2=no answer 3=not a fit + last 4 of their phone"},
                  onerror=b.on_fail(CFG, "S7", "notify_contractor", **who))],
    ])
    flow = [trig, cfg, v, client, b.router("Which call stage?", [
        [gate],
        [dial],
        [screen],
        [connect],
        [reject],
        [goodbye],
        [recent, lookup, b.router("Can this number get texts?", [[mobile_ok, after], [not_mobile, no_text]])],
        [done],
    ])]
    return b.build(flow)


# --------------------------------------------------------------------------- S6 error alert
def error_alert():
    b = Blueprint("LeadLock S6 - Error Alert")
    CFG = 2
    trig = b.webhook("Error report (internal)")
    cfg = b.config()
    v = b.setvars("Clean report", {
        "scenario": m(S(cut("1.scenario", 40))), "step": m(S(cut("1.step", 60))),
        "detail": m(S(cut("1.detail", 500))), "lead_email": m(S(cut("1.lead_email", 120))),
        "lead_phone": m(S(cut("1.lead_phone", 20))), "client_id": m(S(cut("1.client_id", 40))),
    }, filter=filt("Authorized internal call",
                   [cond(m("1.auth"), "text:equal", m(f"{CFG}.internal_key"))]))
    text = ("FirstMinuteReply problem in " + m("3.scenario") + " / " + m("3.step") + ": " + m("3.detail")
            + " | client " + m("3.client_id") + " | lead " + m("3.lead_email") + " " + m("3.lead_phone"))
    routes = [
        [b.airtable("Log to Errors table", "post", "/Errors", CFG,
                    body='{"records":[{"fields":{"scenario":"' + m("3.scenario") + '","step":"'
                         + m("3.step") + '","detail":"' + m("3.detail") + '","lead_email":"'
                         + m("3.lead_email") + '","lead_phone":"' + m("3.lead_phone")
                         + '","client_id":"' + m("3.client_id") + '"}}]}',
                    onerror=[b.ignore()])],
        [b.twilio("SMS to owner", CFG, "Messages",
                  {"To": m(f"{CFG}.owner_phone"), "From": m(f"{CFG}.alert_from_number"), "Body": text},
                  onerror=[b.ignore()])],
        [b.resend("Email to owner", CFG, to=m(f"{CFG}.owner_email"), to_name="FirstMinuteReply owner",
                    from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply Alerts",
                    reply_to=m(f"{CFG}.owner_email"), subject="FirstMinuteReply problem: " + m("3.step"),
                    text=text, html=text, onerror=[b.ignore()])],
    ]
    return b.build([trig, cfg, v, b.router("Notify", routes)])


# --------------------------------------------------------------------------- S8 weekly report
def weekly_report():
    """Mondays: text + email each contractor last week's results (proof the service is working)."""
    b = Blueprint("LeadLock S8 - Weekly Results Report (schedule: Mondays 8:00)")
    CFG = 1
    cfg = b.config()
    clients = b.airtable("Clients getting the report", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({active},{weekly_report},{client_id}!='leadlock-health')", "pageSize": "100"})
    it = b.iterator("Each client", m(f"{clients['id']}.data.records"),
                    filter=filt("Any clients", [cond(m(f"length({clients['id']}.data.records)"), "number:greater", "0")]))
    I = it["id"]
    week = "DATETIME_DIFF(NOW(),CREATED_TIME(),'days')<7"

    def count(label, extra):
        return b.airtable(label, "get", "/Leads", CFG, qs={
            "filterByFormula": "AND({client_id}='" + m(f"{I}.fields.client_id") + "'," + week + extra + ")",
            "fields[]": "response_seconds", "pageSize": "100"})

    all_leads = count("Leads this week", "")
    booked = count("Booked this week", ",{status}='Booked'")
    calls = count("Missed calls caught", ",{source}='missed_call'")
    A, Bk, Mc = all_leads["id"], booked["id"], calls["id"]
    nums = b.setvars("Week in numbers", {
        "leads": m(f"length({A}.data.records)"),
        "booked": m(f"length({Bk}.data.records)"),
        "calls": m(f"length({Mc}.data.records)"),
        "avg_seconds": m(f"round(ifempty(average(map({A}.data.records;\"fields.response_seconds\"));0))"),
        "value": m(f"formatNumber(length({Bk}.data.records) * ifempty({I}.fields.avg_job_value;0);0)"),
    })
    N = nums["id"]
    text = ("FirstMinuteReply weekly for " + m(f"{I}.fields.business_name") + ": " + m(f"{N}.leads")
            + " new leads, answered in " + m(f"{N}.avg_seconds") + "s on average. " + m(f"{N}.calls")
            + " missed calls texted back. " + m(f"{N}.booked") + " marked booked (about $" + m(f"{N}.value")
            + "). Reply 1/2/3 to lead alerts to keep this count right.")
    send = b.router("Send report", [
        [b.twilio("Text the report", CFG, "Messages",
                  {"To": m(f"{I}.fields.owner_phone"), "From": m(f"{I}.fields.twilio_from"), "Body": text},
                  filter=filt("Owner phone set", [cond(m(f"{I}.fields.owner_phone"), "exist")]),
                  onerror=b.on_fail(CFG, "S8", "report_sms", client=m(f"{I}.fields.client_id")))],
        [b.resend("Email the report", CFG, to=m(f"{I}.fields.owner_email"), to_name=m(f"{I}.fields.business_name"),
                    from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply",
                    reply_to=m(f"{CFG}.owner_email"),
                    subject="Your FirstMinuteReply week: " + m(f"{N}.leads") + " leads, " + m(f"{N}.booked") + " booked",
                    text=text, html=text,
                    filter=filt("Owner email set", [cond(m(f"{I}.fields.owner_email"), "exist")]),
                    onerror=b.on_fail(CFG, "S8", "report_email", client=m(f"{I}.fields.client_id")))],
    ])
    return b.build([cfg, clients, it, all_leads, booked, calls, nums, send], instant=False)


# --------------------------------------------------------------------------- S10 data retention
def retention():
    """Daily: delete Leads and Errors older than the retention window (privacy policy)."""
    b = Blueprint("LeadLock S10 - Data Retention (schedule: daily)")
    CFG = 1
    cfg = b.config()

    def purge(table, days_field, default_days):
        old = b.airtable(f"Find {table} past retention", "get", f"/{table}", CFG, qs={
            "filterByFormula": "DATETIME_DIFF(NOW(),CREATED_TIME(),'days')>"
                               + m(f"ifempty({CFG}.{days_field};{default_days})"),
            "fields[]": "created_at", "pageSize": "100"})
        it = b.iterator(f"Each old {table} row", m(f"{old['id']}.data.records"),
                        filter=filt(f"Any old {table}", [cond(m(f"length({old['id']}.data.records)"), "number:greater", "0")]))
        delete = b.airtable(f"Delete {table} row", "delete", f"/{table}/" + m(f"{it['id']}.id"), CFG,
                            onerror=b.on_fail(CFG, "S10", f"delete_{table.lower()}"))
        return [old, it, delete]

    clear_claims = b.mod("datastore:DeleteAllRecords", 1, {}, {"datastore": None, "hardDelete": False},
                         label="Clear double-submit claims (fmr_dedupe)", onerror=[b.ignore()])
    flow = [cfg, b.router("Tables", [purge("Leads", "lead_retention_days", 548),
                                     purge("Errors", "error_retention_days", 90),
                                     [clear_claims]])]
    return b.build(flow, instant=False)


# --------------------------------------------------------------------------- S11 health check
def health_check():
    """Daily: send a test lead through S3, count recent errors, email a report, text on problems."""
    b = Blueprint("LeadLock S11 - Daily Health Check (schedule: daily 8:00)")
    CFG = 1
    cfg = b.config()
    errs = b.airtable("Errors in the last 24h", "get", "/Errors", CFG, qs={
        "filterByFormula": "DATETIME_DIFF(NOW(),CREATED_TIME(),'hours')<24",
        "fields[]": "step", "pageSize": "100"})
    E = errs["id"]
    # One prepaid Twilio balance serves every client: at $0 ALL texts and calls stop.
    bal = b.http("Twilio balance", "https://api.twilio.com/2010-04-01/Accounts/" + m(f"{CFG}.twilio_sid")
                 + "/Balance.json", "get", basic=twilio_auth(CFG), timeout="10")
    bal["onerror"] = [b.resume({"statusCode": "0", "data": ""})]
    Bal = bal["id"]
    probe = b.http("Send test lead to S3", m(f"{CFG}.process_lead_url"), "post", timeout="15",
                   json_body='{"auth":"' + m(f"{CFG}.internal_key") + '","client_record_id":"'
                   + m(f"{CFG}.health_client_record_id") + '","client_id":"leadlock-health",'
                   '"name":"FirstMinuteReply Health","email":"' + m(f"{CFG}.health_email") + '","phone":"",'
                   '"sms_ok":"false","consent_text":"","company":"","service":"Daily health check - ignore",'
                   '"message":"Automated test lead","zip":"","source":"website","campaign":"health-check",'
                   '"dedupe_key":"health|' + m("now") + '","received_at":"' + m("now") + '"}')
    probe["onerror"] = [b.resume({"statusCode": "0", "data": ""})]
    wait = b.mod("util:FunctionSleep", 1, {"duration": 90}, label="Wait 90s for S3")
    found = b.airtable("Did the test lead arrive?", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({email}='" + m(f"{CFG}.health_email")
                           + "',DATETIME_DIFF(NOW(),CREATED_TIME(),'minutes')<10)",
        "maxRecords": "1"})
    F = found["id"]
    status = b.setvars("Health status", {
        "errors": m(f"length({E}.data.records)"),
        "test_lead": m(f"if(length({F}.data.records) > 0; \"passed\"; \"FAILED\")"),
    })
    V = status["id"]
    text = ("FirstMinuteReply daily check: " + m(f"{V}.errors") + " error(s) in the last 24h; test lead "
            + m(f"{V}.test_lead") + "; Twilio balance $" + m(f"ifempty({Bal}.data.balance;\"unknown\")")
            + ". If the test lead failed, open Make and check S1-S6 are ON and "
            "the scenario history for errors.")
    report = b.resend("Email daily report", CFG, to=m(f"{CFG}.owner_email"), to_name="FirstMinuteReply owner",
                        from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply Health",
                        reply_to=m(f"{CFG}.owner_email"),
                        subject="FirstMinuteReply daily check: test lead " + m(f"{V}.test_lead"),
                        text=text, html=text, onerror=[b.ignore()])
    problem = filt("Errors or failed test lead",
                   [cond(m(f"{V}.errors"), "number:greater", "0")],
                   [cond(m(f"{V}.test_lead"), "text:notequal", "passed")])
    sms = b.twilio("Text owner about problems", CFG, "Messages",
                   {"To": m(f"{CFG}.owner_phone"), "From": m(f"{CFG}.alert_from_number"), "Body": text},
                   filter=problem, onerror=[b.ignore()])
    low_text = ("FirstMinuteReply URGENT: Twilio balance is $" + m(f"ifempty({Bal}.data.balance;\"unknown\")")
                + ". At $0 every client's texts and calls stop. Add funds or turn on auto-recharge now: "
                "Twilio Console > Billing.")
    low_balance = b.resend("Email: Twilio balance low", CFG, to=m(f"{CFG}.owner_email"), to_name="FirstMinuteReply owner",
                           from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply Health",
                           reply_to=m(f"{CFG}.owner_email"), subject="URGENT: FirstMinuteReply Twilio balance is low",
                           text=low_text, html=low_text, onerror=[b.ignore()],
                           filter=filt("Balance under $10 or unreadable",
                                       [cond(m(f"{Bal}.statusCode"), "number:notequal", "200")],
                                       [cond(m(f"{Bal}.data.balance"), "number:less", "10")]))
    cleanup = b.airtable("Delete the test lead", "delete", "/Leads/" + m(f"{F}.data.records[1].id"), CFG,
                         filter=filt("Test lead exists", [cond(m(f"length({F}.data.records)"), "number:greater", "0")]),
                         onerror=[b.ignore()])
    quiet_clients = b.airtable("Clients with a quiet-alert", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({active},{alert_if_quiet_days}>0)", "pageSize": "100"})
    Qc = quiet_clients["id"]
    it = b.iterator("Each watched client", m(f"{Qc}.data.records"),
                    filter=filt("Any watched clients", [cond(m(f"length({Qc}.data.records)"), "number:greater", "0")]))
    I = it["id"]
    recent = b.airtable("Any leads recently?", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({client_id}='" + m(f"{I}.fields.client_id")
                           + "',DATETIME_DIFF(NOW(),CREATED_TIME(),'days')<" + m(f"{I}.fields.alert_if_quiet_days") + ")",
        "fields[]": "client_id", "maxRecords": "1"})
    Rq = recent["id"]
    quiet_sms = b.twilio("Text owner: client gone quiet", CFG, "Messages",
                         {"To": m(f"{CFG}.owner_phone"), "From": m(f"{CFG}.alert_from_number"),
                          "Body": "FirstMinuteReply: no leads for " + m(f"{I}.fields.business_name") + " in "
                                  + m(f"{I}.fields.alert_if_quiet_days")
                                  + " days. Check their website form and Facebook connection."},
                         filter=filt("No recent leads", [cond(m(f"length({Rq}.data.records)"), "number:equal", "0")]),
                         onerror=[b.ignore()])
    flow = [cfg, errs, bal, probe, wait, found, status,
            b.router("Report", [[report], [sms], [low_balance], [cleanup], [quiet_clients, it, recent, quiet_sms]])]
    return b.build(flow, instant=False)


# --------------------------------------------------------------------------- validation
REF = re.compile(r"(?<![\w.])(\d+)\.(?=[A-Za-z_])")


# --------------------------------------------------------------------------- S12 marketplace email
MARKET_SENDERS = r"@([a-z0-9-]+\.)*(angi|homeadvisor|google|thumbtack|yelp)\.com$"


def marketplace_email():
    """S12: lead emails from Angi, Google Local Services, Thumbtack or Yelp, forwarded by the
    contractor's inbox (a mail filter) to this scenario's private Make email address.

    The client is the one whose `lead_inbox` (the address the marketplace sends to) is among the
    email's recipients, or who forwarded it by hand. Claude pulls the lead out of the email, then
    the lead goes to S3 like any other. Marketplace customers did not tick LeadLock's SMS consent
    box, so the lead gets a text only when the client's `marketplace_sms` box is ticked (after
    checking the marketplace's terms allow it) and the number is a mobile. Otherwise: email to the
    lead (if any), plus the usual text, urgent call and Airtable row for the contractor.
    Anything that isn't a lead (billing, Gmail's forwarding code) is emailed to the owner.
    """
    b = Blueprint("LeadLock S12 - Marketplace Lead Emails (Angi, Google LSA)")
    CFG = 2
    trig = b.mod("gateway:CustomMailHook", 1, None, {"hook": None, "maxResults": 1},
                 label="Forwarded lead email")
    cfg = b.config()
    text = "ifempty(1.text;replace(1.html;\"/<[^>]*>/g\";space))"
    mail = b.setvars("Email in", {
        "addrs": m(r'replace(lower(join(map(1.to;"address");",") + "," + 1.from.address);'
                   r'"/[^a-z0-9@._+,-]/g";emptystring)'),
        "from": m(r'replace(lower(1.from.address);"/[^a-z0-9@._+-]/g";emptystring)'),
        "subject": m(S(cut("1.subject", 200))),
        "body": m(S(cut(text, 6000))),
    })
    V = mail["id"]
    client = b.airtable("Find client by lead inbox", "get", "/Clients", CFG, qs={
        "filterByFormula": "AND({active},{lead_inbox}!='',FIND(LOWER(TRIM({lead_inbox})),'"
                           + m(f"{V}.addrs") + "')>0)",
        "maxRecords": "1"})
    C = client["id"]
    cf = lambda fld: f"{C}.data.records[1].fields.{fld}"  # noqa: E731
    found = cond(m(f"length({C}.data.records)"), "number:greater", "0")
    inbox = m(f"lower(trim({cf('lead_inbox')}))")
    trusted = filt("Client found, sender is a marketplace or the client",
                   [found, cond(m(f"{V}.from"), "text:pattern", MARKET_SENDERS)],
                   [found, cond(m(f"{V}.from"), "text:equal", inbox)])
    user = "<email>From: " + m(f"{V}.from") + " | Subject: " + m(f"{V}.subject") + " | " + m(f"{V}.body") + "</email>"
    ai = b.claude("Claude: pull out the lead", CFG, load("prompts/marketplace-extract-system.txt"), user,
                  json.loads(load("prompts/schemas.json"))["marketplace"], max_tokens=800)
    ai["filter"] = trusted
    A = ai["id"]

    def owner_mail(label, subject, **kw):
        body = ("Email to the FirstMinuteReply lead inbox for client " + m(f"{C}.data.records[1].fields.client_id")
                + ". From " + m(f"{V}.from") + ". Subject: " + m(f"{V}.subject") + ". " + m(cut(f"{V}.body", 3000)))
        return b.resend(label, CFG, to=m(f"{CFG}.owner_email"), to_name="FirstMinuteReply owner",
                        from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply",
                        reply_to=m(f"{CFG}.owner_email"), subject=subject, text=body, html=body,
                        onerror=[b.ignore()], **kw)

    ok, bad = claude_ok(A)
    parse = b.parse_json("Parse lead JSON", ai_text(A), filter=ok,
                         onerror=[b.resume({"is_lead": False})])
    P = parse["id"]
    lead = b.setvars("Lead from email", {
        "name": m(S(cut(f"ifempty({P}.name;\"there\")", 80))),
        "email": m(cut(r"replace(lower(trim(" + f"{P}.email" + r'));"/[^a-z0-9@._+-]/g";emptystring)', 120)),
        "digits": m(cut(r"replace(" + f"{P}.phone" + r';"/\D/g";emptystring)', 15)),
        "zip": m(cut(r"replace(" + f"{P}.zip" + r';"/\D/g";emptystring)', 5)),
        "service": m(S(cut(f"{P}.service", 160))),
        "message": m(S(cut(f"{P}.message", 1000))),
        "source": m(f"{P}.platform"),
    }, filter=filt("Is a lead", [cond(m(f"{P}.is_lead"), "text:equal", "true")]))
    L0 = lead["id"]
    phone = b.setvars("Normalize phone", {
        "phone": "+1" + m(f"if(length({L0}.digits) = 11; substring({L0}.digits;1;11); {L0}.digits)"),
        # Google message leads often have no phone or email: the name and job keep them apart.
        "dedupe_key": m(cf("client_id")) + "|" + m(f"{L0}.digits") + "|" + m(f"{L0}.email") + "|"
                      + m(cut(rf'replace(lower({L0}.name + {L0}.service);"/[^a-z0-9]/g";emptystring)', 60)),
    })
    N = phone["id"]
    who = {"email": m(f"{L0}.email"), "phone": m(f"{N}.phone"), "client": m(cf("client_id"))}
    dup = b.airtable("Check duplicate (24 h)", "get", "/Leads", CFG, qs={
        "filterByFormula": "AND({dedupe_key}='" + m(f"{N}.dedupe_key")
                           + "',DATETIME_DIFF(NOW(),CREATED_TIME(),'hours')<24)",
        "maxRecords": "1"})
    D = dup["id"]
    new = cond(m(f"length({D}.data.records)"), "number:equal", "0")
    pattern = r"^\+1[2-9]\d{9}$"

    def forward(label, phone_expr, sms_ok, **kw):
        fields = {
            "auth": m(f"{CFG}.internal_key"),
            "client_record_id": m(f"{C}.data.records[1].id"),
            "client_id": m(cf("client_id")), "name": m(f"{L0}.name"), "email": m(f"{L0}.email"),
            "phone": phone_expr, "sms_ok": sms_ok,
            "consent_text": "Marketplace lead (" + m(f"{L0}.source") + "). No FirstMinuteReply SMS consent box.",
            "company": "", "service": m(f"{L0}.service"), "message": m(f"{L0}.message"),
            "zip": m(f"{L0}.zip"), "source": m(f"{L0}.source"), "campaign": m(f"{L0}.source") + "_email",
            "dedupe_key": m(f"{N}.dedupe_key"), "received_at": m("now"),
        }
        body = "{" + ",".join(f'"{k}":"{v}"' for k, v in fields.items()) + "}"
        return b.http(label, m(f"{CFG}.process_lead_url"), "post", json_body=body, timeout="15",
                      onerror=b.on_fail(CFG, "S12", "handoff_to_S3", **who), **kw)

    sms_allowed = cond(m(cf("marketplace_sms")), "text:equal", "true")
    lookup = b.http("Twilio Lookup (mobile?)",
                    "https://lookups.twilio.com/v2/PhoneNumbers/" + m(f"{N}.phone"), "get",
                    qs={"Fields": "line_type_intelligence"}, basic=twilio_auth(CFG), timeout="10",
                    filter=filt("New, texting on for this client, phone looks valid",
                                [new, sms_allowed, cond(m(f"{N}.phone"), "text:pattern", pattern)]))
    lookup["onerror"] = [b.resume({"statusCode": "0", "data": ""})]
    LK = lookup["id"]
    mobile = [cond(m(f"{LK}.data.valid"), "text:equal", "true"),
              cond(m(f"{LK}.data.line_type_intelligence.type"), "text:notequal", "landline")]
    not_mobile = filt("Not a mobile",
                      [cond(m(f"{LK}.data.valid"), "text:notequal", "true")],
                      [cond(m(f"{LK}.data.line_type_intelligence.type"), "text:equal", "landline")])
    texting = [lookup, b.router("Mobile?", [
        [forward("Send to S3 (SMS ok)", m(f"{N}.phone"), "true", filter=filt("Mobile", mobile))],
        [forward("Send to S3 (no SMS, landline)", m(f"{N}.phone"), "false", filter=not_mobile)],
    ])]
    no_text = [forward("Send to S3 (no SMS)",
                       m(f"if({N}.phone = \"+1\"; emptystring; {N}.phone)"), "false",
                       filter=filt("New, no texting for this lead",
                                   [new, cond(m(cf("marketplace_sms")), "text:notequal", "true")],
                                   [new, cond(m(f"{N}.phone"), "text:notpattern", pattern)]))]
    is_lead_route = [lead, phone, dup, b.router("Text the lead?", [texting, no_text])]
    not_lead = owner_mail("Email owner (not a lead)", "Not a lead: " + m(f"{V}.subject"),
                          filter=filt("Not a lead", [cond(m(f"{P}.is_lead"), "text:notequal", "true")]))
    route_ai = [parse, b.router("Lead?", [is_lead_route, [not_lead]])]
    route_fail = [b.alert(CFG, "S12", "claude_failed", "Claude could not read a forwarded lead email; "
                          "it was emailed to you as is"),
                  owner_mail("Email owner (Claude failed)", "Check this lead email: " + m(f"{V}.subject"))]
    route_fail[0]["filter"] = bad
    after = b.router("Claude ok?", [route_ai, route_fail])
    # No match or an untrusted sender: email it to the owner as is. This is also how Gmail's
    # forwarding confirmation code reaches you when a client's forwarding is set up.
    stranger = owner_mail("Email owner (no client matched)", "Unmatched email: " + m(f"{V}.subject"))
    stranger["filter"] = filt("No client or untrusted sender",
                              [cond(m(f"length({C}.data.records)"), "number:equal", "0")],
                              [found, cond(m(f"{V}.from"), "text:notpattern", MARKET_SENDERS),
                               cond(m(f"{V}.from"), "text:notequal", inbox)])
    flow = [trig, cfg, mail, client, b.router("Known client?", [[ai, after], [stranger]])]
    return b.build(flow, sequential=True)



# --------------------------------------------------------------------------- S13 mystery shop
def mystery_shop():
    """S13: logs the first reply from each mystery-shopped contractor (sales prospecting, not
    client work). The owner's mystery-shop Gmail forwards everything (contractor emails, and
    Google Voice notices of texts, missed calls and voicemails) to this scenario's private Make
    email address. Claude matches the email to one of the 10 prospects. The first match per
    prospect is saved in the fmr_mystery_shop data store ("overwrite: false", so later replies
    are ignored). Unmatched contractor replies and Gmail's forwarding code go to the owner.
    Turn it off when the mystery shop is done.
    """
    b = Blueprint("LeadLock S13 - Mystery Shop Reply Logger")
    CFG = 2
    trig = b.mod("gateway:CustomMailHook", 1, None, {"hook": None, "maxResults": 1},
                 label="Forwarded reply")
    cfg = b.config()
    text = "ifempty(1.text;replace(1.html;\"/<[^>]*>/g\";space))"
    mail = b.setvars("Email in", {
        "from": m(r'replace(lower(1.from.address);"/[^a-z0-9@._+-]/g";emptystring)'),
        "subject": m(S(cut("1.subject", 200))),
        "body": m(S(cut(text, 4000))),
    })
    V = mail["id"]

    def owner_mail(label, subject, **kw):
        body = ("Mystery shop logger. From " + m(f"{V}.from") + ". Subject: " + m(f"{V}.subject")
                + ". " + m(cut(f"{V}.body", 3000)))
        return b.resend(label, CFG, to=m(f"{CFG}.owner_email"), to_name="FirstMinuteReply owner",
                        from_email=m(f"{CFG}.alert_from_email"), from_name="FirstMinuteReply",
                        reply_to=m(f"{CFG}.owner_email"), subject=subject, text=body, html=body,
                        onerror=[b.ignore()], **kw)

    google_fwd = cond(m(f"{V}.from"), "text:contain", "forwarding-noreply@google.com")
    code_mail = owner_mail("Email owner (Gmail forwarding code)", "Gmail forwarding code: " + m(f"{V}.subject"),
                           filter=filt("Gmail forwarding confirmation", [google_fwd]))
    user = "<email>From: " + m(f"{V}.from") + " | Subject: " + m(f"{V}.subject") + " | " + m(f"{V}.body") + "</email>"
    ai = b.claude("Claude: which contractor?", CFG, load("prompts/mystery-shop-system.txt"), user,
                  json.loads(load("prompts/schemas.json"))["mystery_shop"], max_tokens=400)
    ai["filter"] = filt("Not Gmail's forwarding code",
                        [cond(m(f"{V}.from"), "text:notcontain", "forwarding-noreply@google.com")])
    A = ai["id"]
    ok, bad = claude_ok(A)
    parse = b.parse_json("Parse match", ai_text(A), filter=ok,
                         onerror=[b.resume({"match": "none", "is_contractor_reply": True})])
    P = parse["id"]
    save = b.mod("datastore:AddRecord", 1, {
        "key": m(f"{P}.match"), "overwrite": False,
        "data": {"company": m(f"{P}.match"), "reply_at": m("now"), "via": m(f"{P}.via"),
                 "note": m(S(cut(f"{P}.note", 200))), "sender": m(f"{V}.from"),
                 "subject": m(f"{V}.subject")}},
        {"datastore": None}, label="Save first reply (later ones ignored)",
        filter=filt("Matched a prospect", [cond(m(f"{P}.match"), "text:notequal", "none")]),
        onerror=[b.ignore()])
    unmatched = owner_mail("Email owner (reply not matched)", "Mystery shop: check this reply: " + m(f"{V}.subject"),
                           filter=filt("Contractor reply, no match",
                                       [cond(m(f"{P}.match"), "text:equal", "none"),
                                        cond(m(f"{P}.is_contractor_reply"), "text:equal", "true")]))
    failed = owner_mail("Email owner (Claude failed)", "Mystery shop: check this reply: " + m(f"{V}.subject"),
                        filter=bad)
    flow = [trig, cfg, mail, b.router("Forwarding code?", [
        [code_mail],
        [ai, b.router("Claude ok?", [[parse, b.router("Matched?", [[save], [unmatched]])], [failed]])],
    ])]
    return b.build(flow, sequential=True)

def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def validate(bp) -> list[str]:
    errors, seen = [], set()

    def check_refs(obj, known, where):
        for s in strings(obj):
            rest = re.sub(r"\{\{.*?\}\}", "", s, flags=re.S)
            if "{{" in rest or "}}}" in s:
                errors.append(f"{where}: ambiguous braces in {s[:60]!r}")
            for expr in re.findall(r"\{\{(.*?)\}\}", s, flags=re.S):
                # Make's saved-blueprint grammar needs text and /regex/ arguments in double quotes;
                # unquoted ones import fine but fail "Scenario validation" when the scenario starts.
                if re.search(r"[;(]\s*/", expr) or re.search(r";\s*'\s*\)", expr):
                    errors.append(f"{where}: unquoted regex/text argument in {expr[:60]!r}")
                for n in REF.findall(expr):
                    if int(n) not in known:
                        errors.append(f"{where}: reference to module {n} not on this path")

    def walk(flow, known):
        known = set(known)
        for d in flow:
            if d["id"] in seen:
                errors.append(f"duplicate id {d['id']}")
            seen.add(d["id"])
            label = f"module {d['id']} ({d['metadata']['designer'].get('name', d['module'])})"
            check_refs(d.get("filter"), known, label + " filter")
            check_refs(d.get("mapper"), known, label)
            for h in d.get("onerror", []):
                seen.add(h["id"])
                check_refs(h.get("mapper"), known, f"error handler {h['id']}")
            # Field names and types must match Make's module schemas (checked with Make's validator,
            # 2026-11-30). A wrong name is silently dropped on import, so fail the build instead.
            mp = d.get("mapper") or {}
            if d["module"] == "http:ActionSendData" and not d.get("onerror") and (
                    bp["metadata"].get("instant") or label.split("(", 1)[-1].startswith("Alert S6")):
                errors.append(f"{label}: web call needs an error handler")
            if d["module"] == "http:ActionSendData" and mp.get("bodyType") == "x_www_form_urlencoded":
                if "fields" in mp or not isinstance(mp.get("formFields"), list):
                    errors.append(f"{label}: form body must be in 'formFields'")
            if d["module"] == "util:SetVariables" and "scope" in mp:
                errors.append(f"{label}: 'scope' is not a Set variables field")
            for mod_name, key in (("builtin:Break", "count"), ("builtin:Break", "interval"),
                                  ("util:FunctionSleep", "duration"), ("gateway:WebhookRespond", "status")):
                if d["module"] == mod_name and not isinstance(mp.get(key), int):
                    errors.append(f"{label}: '{key}' must be a number")
            for h in d.get("onerror", []):
                hm = h.get("mapper") or {}
                if h["module"] == "builtin:Break" and not all(isinstance(hm.get(k), int) for k in ("count", "interval")):
                    errors.append(f"error handler {h['id']}: Break count/interval must be numbers")
            if d["module"] == "http:ActionSendData" and d["mapper"].get("bodyType") == "raw":
                body = re.sub(r"\{\{.*?\}\}", "0", d["mapper"]["data"], flags=re.S)
                try:
                    json.loads(body)
                except json.JSONDecodeError as e:
                    errors.append(f"{label}: JSON body invalid ({e})")
            known.add(d["id"])
            for r in d.get("routes", []):
                walk(r["flow"], known)

    walk(bp["flow"], set())
    return errors


FMR_FB_CONSENT = ("I agree to receive text messages from FirstMinuteReply (InvolvingLife LLC) about my request. "
                  "Msg & data rates may apply. Msg frequency varies (1-3 per inquiry). Reply STOP to opt out, "
                  "HELP for help. Consent is not a condition of purchase. (Facebook Instant Form custom disclaimer)")


def main():
    OUT.mkdir(exist_ok=True)
    builds = {
        "S1-web-intake.json": intake("LeadLock S1 - Website Intake", fb=False),
        "S2-facebook-intake.json": intake("LeadLock S2 - Facebook Lead Ads Intake", fb=True),
        "S2-fb-firstminutereply.json": intake("LeadLock S2 FB - firstminutereply (Facebook Page leads)", fb=True,
                                              live={"client_id": "firstminutereply", "consent_text": FMR_FB_CONSENT}),
        "S3-process-lead.json": process_lead(),
        "S4-followup-24h.json": followup(),
        "S5-sms-replies.json": replies(),
        "S6-error-alert.json": error_alert(),
        "S7-missed-call.json": missed_call(),
        "S8-weekly-report.json": weekly_report(),
        "S10-data-retention.json": retention(),
        "S11-health-check.json": health_check(),
        "S12-marketplace-email.json": marketplace_email(),
        "S13-mystery-shop.json": mystery_shop(),
    }
    failed = False
    for fname, bp in builds.items():
        errs = validate(bp)
        n = sum(1 for _ in _iter_modules(bp["flow"]))
        status = "OK" if not errs else "FAIL"
        print(f"{status:4}  {fname:26} {n:3} modules")
        for e in errs:
            print("      -", e)
        failed |= bool(errs)
        (OUT / fname).write_text(json.dumps(bp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sys.exit(1 if failed else 0)


def _iter_modules(flow):
    for d in flow:
        yield d
        yield from d.get("onerror", [])
        for r in d.get("routes", []):
            yield from _iter_modules(r["flow"])


if __name__ == "__main__":
    main()
