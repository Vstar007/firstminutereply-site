"""LeadLock cloud review: the Morning / Night Review, run by GitHub Actions so it doesn't need the PC.

Read-only. Runs the same checks as `leadlock_watch.py all` (cloud mode), builds the full report
(all 15 named checks from automation/leadlock/CHECKS.md plus every live test line), and:
  - emails it to the owner through Resend,
  - writes it to the GitHub job summary,
  - saves it to $LEADLOCK_REPORTS (default ./reports).

Keys come only from environment variables (GitHub Actions secrets), never from files:
  MAKE_API_TOKEN, AIRTABLE_TOKEN, TWILIO_ACCOUNT_SID, TWILIO_API_KEY, TWILIO_API_SECRET, RESEND_KEY,
  OWNER_EMAIL (where the report goes).
Exits 1 if anything is BROKEN, so GitHub also emails you about a failed run.

Local dry run (prints, does not email):  python scripts/leadlock_cloud_review.py --no-email
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
import traceback
import urllib.request
from pathlib import Path
try:
    from zoneinfo import ZoneInfo
    DENVER = ZoneInfo("America/Denver")
except Exception:  # Windows without tzdata: close enough for a local dry run
    DENVER = dt.timezone(dt.timedelta(hours=-7))

# A pasted secret can carry a stray space or line break; that alone makes services answer 401.
for _k in ("MAKE_API_TOKEN", "AIRTABLE_TOKEN", "TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET",
           "RESEND_KEY", "OWNER_EMAIL"):
    if os.environ.get(_k):
        os.environ[_k] = os.environ[_k].strip()
os.environ.setdefault("LEADLOCK_CLOUD", "1")
os.environ.setdefault("LEADLOCK_REPORTS", str(Path.cwd() / "reports"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import leadlock_watch as w  # noqa: E402

CLEAN_WEEK_ENDS = dt.date(2026, 12, 10)
REMINDERS = [  # also in the phone calendar file "LeadLock reminders.ics"
    (dt.date(2026, 12, 24), "Namecheap Private Email trial ends Dec 26: keep or cancel"),
    (dt.date(2026, 12, 26), "Make Core renews ($16)"),
    (dt.date(2027, 1, 26), "Reconnect Facebook Lead Ads in Make (expires Feb 2)"),
    (dt.date(2027, 2, 23), "90-day key rotation due"),
    (dt.date(2027, 7, 1), "File the Colorado periodic report"),
]
STATUS = {"FAIL": "BROKEN", "WARN": "WATCH", "PASS": "OK"}
RANK = {"BROKEN": 3, "WATCH": 2, "NOT RUN": 1, "OK": 0}

# (#, name, what it does, when it runs, which watch lines decide its status)
CHECKS = [
    (1, "Lead Guard", "Safety gates on every lead: bot check, consent, duplicates, daily cap, AI reply check, backup reply, STOP",
     "Every lead", ("S1 ", "S3 ", "S4 ", "S5 ", "S7 ", "S12 ", "Deployed scenarios match")),
    (2, "Error Alarm", "Texts and emails you the moment anything fails (S6)", "The moment anything fails",
     ("S6 ", "Errors logged")),
    (3, "Health Check", "Sends a test lead through the whole system (S11)", "Daily 8:00 AM",
     ("S11 ", "End-to-end test lead")),
    (4, "Balance Alarm", "Emails you when Twilio drops under $10", "Daily 8:00 AM",
     ("Twilio balance", "Make subscription paid")),
    (5, "Data Cleanup", "Deletes old data as the privacy policy promises (S10)", "Daily 3:00 AM", ("S10 ",)),
    (6, "Weekly Report", "Sends each client their results (S8)", "Mondays 8:00 AM", ("S8 ",)),
    (7, "Spend Alarm", "Twilio alerts if more than $20 is spent in a day", "Always", ("Twilio daily spending alarm",)),
    (8, "Ops Watch", "Everything running, answering leads fast, no errors", "Morning and Night Review", ("@ops",)),
    (9, "Security Watch", "Exposed keys, website, Make, Twilio, client data, consent", "Morning and Night Review",
     ("@security",)),
    (10, "First Client Watch", "Balance under $5; reminds you of the first-client upgrades", "Morning and Night Review",
     ("Twilio balance", "Active paying clients")),
    (11, "Clean Week", "Counts clean days for setup step 6.4", f"Daily until {CLEAN_WEEK_ENDS:%b %d}",
     ("End-to-end test lead", "Errors logged")),
    (12, "Reminders", "One-time dates (renewals, reconnects, key rotation, state report)", "On their dates", ()),
    (13, "Go-Live Gate", "Must pass before a client's first real lead", "Each review, for every paying client", ("@golive",)),
    (14, "Spot Check", "One-off checks: keys, Twilio, Airtable, balance", "On demand", ()),
    (15, "Audit", "Go-to-market audit, READY TO SELL or NOT READY", "Morning Review on the PC, or /audit", ()),
]


def lines_for(keys):
    out = []
    for sec, lvl, chk, det in w.results:
        for k in keys:
            if (k.startswith("@") and sec == k[1:]) or (not k.startswith("@") and chk.startswith(k)):
                out.append((sec, lvl, chk, det))
                break
    return out


def detail_of(line):
    return line[2] + (f": {line[3]}" if line[3] else "")


def status_rows(errors):
    today = dt.datetime.now(DENVER).date()
    paying = next((r for r in w.results if r[2] == "Active paying clients"), None)
    n_paying = int(paying[3].split()[0]) if paying and paying[3][:1].isdigit() else 0
    rows = []
    for num, name, what, when, keys in CHECKS:
        got = lines_for(keys)
        if num == 12:
            nxt = next(((d, t) for d, t in REMINDERS if d >= today), None)
            st, latest = "OK", (f"Next: {nxt[0]:%b %d %Y}, {nxt[1]}" if nxt else "none left") + " (in your phone calendar)"
        elif num == 13 and n_paying == 0:
            st, latest = "OK", "Not needed yet: 0 paying clients"
        elif num == 14:
            st, latest = "OK", "On demand: python scripts/leadlock_verify.py <check>"
        elif num == 15:
            st, latest = "OK", "Not run in the cloud. See the latest Morning Review on the PC, or type /audit"
        elif num == 11 and today > CLEAN_WEEK_ENDS:
            st, latest = "OK", "Finished"
        elif num == 10:
            bal = next((l for l in got if l[2] == "Twilio balance"), None)
            try:
                amount = float(bal[3].split("$")[1].split()[0]) if bal else None
            except (IndexError, ValueError):
                amount = None
            if amount is None:
                st, latest = "NOT RUN", "Balance not read"
            elif amount < 5:
                st, latest = "BROKEN", f"Balance ${amount:.2f}, under $5"
            elif n_paying:
                st, latest = "WATCH", f"{n_paying} paying client(s): upgrade Airtable, turn on auto-recharge, S4 hourly, make the site repo private (GitHub Pro first)"
            else:
                st, latest = "OK", f"Balance ${amount:.2f}, no paying clients yet"
        elif not got:
            st, latest = "NOT RUN", errors.get(num, "No result (see errors below)")
        else:
            st = max((STATUS[l[1]] for l in got), key=RANK.get)
            bad = [l for l in got if l[1] != "PASS"]
            latest = "; ".join(detail_of(l) for l in bad) if bad else (
                f"All {len(got)} checks passed" if len(got) > 2 else "; ".join(detail_of(l) for l in got))
        rows.append((num, name, what, when, st, latest))
    return rows


TODO = [
    (("S1 ", "S2 ", "S3 ", "S4 ", "S5 ", "S6 ", "S7 ", "S8 ", "S10 ", "S11 ", "End-to-end", "Every lead answered",
      "24 h follow-up", "Texts delivered", "Errors logged", "First text", "Answer speed", "Claude wrote"),
     "Real leads may be affected. Open Make, read the error in History, and bring it to the FirstMinuteReply setup session."),
    (("No live key", "No key-shaped"), "Rotate that key now, then delete the copy."),
    (("Deployed scenarios", "Only the expected Make webhooks", "Every scenario has", "Twilio numbers point",
      "Outbound calls", "Twilio daily spending alarm"),
     "The setup was changed outside the reviewed process. Bring it to the FirstMinuteReply setup session."),
    (("Each lead belongs", "No leads processed", "Texts only to consented", "Nobody texted after"),
     "Possible customer-data or consent problem. Pause that client (untick active in Airtable Clients) and bring it to the setup session."),
    (("Twilio balance",), "Top up Twilio or turn on auto-recharge."),
    (("Private files", "HTTP redirects", "HTTPS certificate", "Website", "Email domain"),
     "Website or email security problem. Bring it to the setup session."),
]


def todo_lines(errors):
    out = []
    for sec, lvl, chk, det in w.results:
        if lvl == "PASS":
            continue
        if "could not read (HTTP 40" in det:
            fix = ("The monitor's key can't read this, so the check couldn't run. FirstMinuteReply itself is not affected. "
                   "Fix the key's value or permissions (automation/leadlock/monitor/README.md).")
        else:
            fix = next((f for keys, f in TODO if any(chk.startswith(k) for k in keys)), "Bring it to the FirstMinuteReply setup session.")
        out.append(f"{STATUS[lvl]}: {chk}. {fix}")
    out += [f"BROKEN: {e}" for e in errors.values()]
    return out or ["Nothing to do."]


def changes(prev_path: Path, rows):
    if not prev_path.exists():
        return ["No earlier cloud review to compare with."]
    try:
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
    except Exception:
        return ["Earlier review could not be read."]
    out = []
    before = {r[1]: r[4] for r in prev.get("rows", [])}
    for r in rows:
        if before.get(r[1]) and before[r[1]] != r[4]:
            out.append(f"{r[1]}: {before[r[1]]} -> {r[4]}")
    pv, cv = prev.get("lines", {}), {c: (l, d) for _, l, c, d in w.results}
    for c, (l, d) in cv.items():
        if c in pv and pv[c][0] != l:
            out.append(f"{c}: {pv[c][0]} -> {l}")
    for k in ("Twilio balance", "Real leads (72 h)"):
        if k in pv and k in cv and pv[k][1] != cv[k][1]:
            out.append(f"{k}: {pv[k][1]} -> {cv[k][1]}")
    return out or ["Nothing changed."]


def build(kind, rows, errors, changed):
    now = dt.datetime.now(DENVER)
    counts = {s: sum(1 for r in rows if r[4] == s) for s in ("OK", "WATCH", "BROKEN", "NOT RUN")}
    get = {c: d for _, _, c, d in w.results}
    head = (f"{kind} {now:%Y-%m-%d %I:%M %p} MT: {counts['OK']} OK, {counts['WATCH']} WATCH, {counts['BROKEN']} BROKEN"
            + (f", {counts['NOT RUN']} NOT RUN" if counts["NOT RUN"] else ""))
    facts = (f"Twilio balance {get.get('Twilio balance', 'n/a').split(' (')[0]} | "
             f"Real leads 72 h: {get.get('Real leads (72 h)', 'n/a')} | Paying clients: {get.get('Active paying clients', 'n/a').split(' (')[0]}")
    md = [f"# {head}", "", facts, "", "## All 15 checks", "",
          "| # | Name | What it does | When it runs | Status | Latest result |", "|---|---|---|---|---|---|"]
    md += [f"| {n} | {nm} | {wh} | {wn} | **{st}** | {lt.replace('|', '/')} |" for n, nm, wh, wn, st, lt in rows]
    md += ["", "## Live tests and checks"]
    for sec, title in (("ops", "OPS"), ("security", "SECURITY"), ("golive", "GO-LIVE GATE")):
        sel = [r for r in w.results if r[0] == sec]
        if sec == "ops":
            sel.sort(key=lambda r: 0 if r[2].startswith("End-to-end") else 1)
        if sel:
            md += ["", f"**{title}**", ""] + [f"- {l} {detail_of((s, l, c, d))}" for s, l, c, d in sel]
    md += ["", "## Scheduled runs",
           "",
           "- Cloud Morning Review: about 8:45 AM MT. Cloud Night Review: about 9:00 PM MT (GitHub may start them up to 30 minutes late).",
           "- On the PC (when it's on): the same reviews in the Claude app, plus the full audit.",
           "", "## What to do", ""] + [f"- {t}" for t in todo_lines(errors)]
    md += ["", "## Changed since the last review", ""] + [f"- {c}" for c in changed]
    md += ["", "## Audit", "", "- Runs on the PC (Morning Review) or with /audit. Not part of the cloud review."]
    return head, counts, "\n".join(md) + "\n"


def to_html(md: str) -> str:
    out, in_table = [], False
    for line in md.split("\n"):
        esc = html.escape(line).replace("**", "")
        if line.startswith("|"):
            if set(line.replace("|", "").strip()) <= {"-"}:
                continue
            cells = [c.strip() for c in esc.strip("|").split("|")]
            if not in_table:
                out.append('<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;font-size:13px">')
                in_table = True
                out.append("<tr>" + "".join(f"<th align=left>{c}</th>" for c in cells) + "</tr>")
                continue
            color = {"BROKEN": "#fdd", "WATCH": "#ffe9b3", "NOT RUN": "#eee"}.get(cells[4] if len(cells) > 4 else "", "")
            out.append(f'<tr style="background:{color}">' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if line.startswith("# "):
            out.append(f"<h2>{esc[2:]}</h2>")
        elif line.startswith("## "):
            out.append(f"<h3>{esc[3:]}</h3>")
        elif line.startswith("- "):
            col = "#b00" if " FAIL " in line or line.startswith("- BROKEN") else ("#a60" if " WARN " in line or line.startswith("- WATCH") else "#222")
            out.append(f'<div style="color:{col}">&bull; {esc[2:]}</div>')
        elif line.strip():
            out.append(f"<p>{esc}</p>")
    if in_table:
        out.append("</table>")
    return '<div style="font-family:Arial,sans-serif;font-size:14px">' + "\n".join(out) + "</div>"


def send_email(subject, md):
    key, to = os.environ.get("RESEND_KEY"), os.environ.get("OWNER_EMAIL")
    if not key or not to:
        print("Email not sent: RESEND_KEY or OWNER_EMAIL missing")
        return False
    body = json.dumps({"from": "FirstMinuteReply Monitor <monitor@firstminutereply.com>", "to": [to], "subject": subject,
                       "html": to_html(md), "text": md}).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "leadlock-monitor/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"Email sent: HTTP {r.status}")
            return True
    except Exception as e:
        print(f"Email failed: {str(e)[:120]}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-email", action="store_true")
    a = ap.parse_args()
    now = dt.datetime.now(DENVER)
    kind = "Morning Review" if now.hour < 15 else "Night Review"
    w.v.os.environ.setdefault("AIRTABLE_BASE_ID", w.BASE_ID)
    errors = {}
    for num, fn in ((8, w.ops), (9, w.security)):
        try:
            fn()
        except SystemExit as e:
            errors[num] = f"{'Ops' if num == 8 else 'Security'} Watch stopped: {e}"
        except Exception as e:
            errors[num] = f"{'Ops' if num == 8 else 'Security'} Watch crashed: {type(e).__name__}: {str(e)[:120]}"
            traceback.print_exc()
    # Go-Live Gate for every paying client.
    try:
        paying = [c["fields"]["client_id"] for c in (w.cached("clients", w.clients) or [])
                  if c["fields"].get("active") and c["fields"].get("client_id") not in w.INTERNAL
                  and not str(c["fields"].get("client_id", "")).startswith("test-")]
        for cid in paying:
            w.golive(cid)
    except Exception as e:
        errors[13] = f"Go-Live Gate crashed: {type(e).__name__}: {str(e)[:120]}"
    rows = status_rows(errors)
    reports = Path(os.environ["LEADLOCK_REPORTS"])
    reports.mkdir(parents=True, exist_ok=True)
    last = reports / "last-cloud-review.json"
    head, counts, md = build(kind, rows, errors, changes(last, rows))
    last.write_text(json.dumps({"rows": rows, "lines": {c: (l, d) for _, l, c, d in w.results}}), encoding="utf-8")
    name = f"cloud-review-{now:%Y-%m-%d}-{'morning' if kind.startswith('Morning') else 'night'}.md"
    (reports / name).write_text(md, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print("\n" + md)
    subject = (("URGENT: " if counts["BROKEN"] else "") + f"FirstMinuteReply {kind}: {counts['OK']} OK, {counts['WATCH']} WATCH, "
               f"{counts['BROKEN']} BROKEN")
    if not a.no_email:
        send_email(subject, md)
    sys.exit(1 if counts["BROKEN"] else 0)


if __name__ == "__main__":
    main()
