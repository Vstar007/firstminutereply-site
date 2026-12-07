"""Deploy a LeadLock blueprint into Make from its file (no hand importing, no retyping).

Reads automation/leadlock/blueprints/<file>, fills in the data store (and the webhook for instant
scenarios), then creates the scenario in Make or updates an existing one. The Make API token comes
from Windows Credential Manager (`leadlock_secrets.py set make_api_token`) and is never printed.

  python scripts/leadlock_make_deploy.py S3                    # create webhook + scenario (inactive)
  python scripts/leadlock_make_deploy.py S3 --scenario-id 123  # update that scenario's blueprint
  python scripts/leadlock_make_deploy.py S4 --schedule '{"type":"indefinitely","interval":3600}'

New scenarios start OFF. Prints the scenario id and, for instant scenarios, the webhook URL.
Standard library + keyring only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINTS = ROOT / "automation" / "leadlock" / "blueprints"
API = "https://us2.make.com/api/v2"
TEAM = 2509944
DATASTORE = 212500          # fmr_config  (read by "Load fmr_config")
DEDUPE_STORE = 217893       # fmr_dedupe  (double-submit claims in S1/S2, cleared by S10)
SHOP_STORE = 221132         # fmr_mystery_shop (S13: first reply per prospect)


def token() -> str:
    try:
        import keyring
        t = keyring.get_password("LeadLock", "make_api_token")
    except Exception:
        t = None
    if not t:
        sys.exit("FAIL: no Make API token saved. Run: python scripts/leadlock_secrets.py set make_api_token")
    return t


def call(method, path, body=None, tok=""):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Token {tok}", "Content-Type": "application/json",
                                          "User-Agent": "leadlock-deploy/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def must(res, what):
    st, data = res
    if st >= 300:
        sys.exit(f"FAIL: {what}: HTTP {st}: {str(data)[:400]}")
    return data


def find_file(code: str) -> Path:
    hits = sorted(BLUEPRINTS.glob(f"{code.upper()}-*.json"))
    if len(hits) != 1:
        sys.exit(f"FAIL: expected one blueprint for {code}, found {[h.name for h in hits]}")
    return hits[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("code", help="S1 to S13 (e.g. S3)")
    ap.add_argument("--scenario-id", type=int, help="update this existing scenario instead of creating one")
    ap.add_argument("--hook-id", type=int, help="reuse this webhook instead of creating a new one")
    ap.add_argument("--schedule", help='scheduling JSON, e.g. {"type":"indefinitely","interval":3600}')
    ap.add_argument("--file", help="deploy this blueprint file instead (e.g. a one-lead test copy)")
    a = ap.parse_args()
    tok = token()
    path = Path(a.file) if a.file else find_file(a.code)
    bp = json.loads(path.read_text(encoding="utf-8"))
    flow = bp["flow"]
    def fill(mods):
        for d in mods:
            if d["module"] == "datastore:GetRecord":
                d["parameters"]["datastore"] = DATASTORE
            elif d["module"] in ("datastore:AddRecord", "datastore:DeleteAllRecords"):
                d["parameters"]["datastore"] = SHOP_STORE if a.code.upper() == "S13" else DEDUPE_STORE
            for r in d.get("routes", []):
                fill(r["flow"])
    fill(flow)

    hook_url = None
    if flow[0]["module"].startswith("facebook-lead-ads:"):
        # Facebook "New Lead" is an app webhook: create it first (hooks_create, type
        # facebook-lead-ads-new-event, with the connection, Page and form) and pass --hook-id.
        if not a.hook_id:
            sys.exit("Facebook trigger: pass --hook-id of the facebook-lead-ads-new-event webhook")
        flow[0]["parameters"]["__IMTHOOK__"] = a.hook_id
    elif flow[0]["module"] in ("gateway:CustomWebHook", "gateway:CustomMailHook"):
        mail = flow[0]["module"] == "gateway:CustomMailHook"
        hook_id = a.hook_id
        if not hook_id and a.scenario_id:
            sc = must(call("GET", f"/scenarios/{a.scenario_id}", tok=tok), "read scenario")["scenario"]
            hook_id = sc.get("hookId")
        if not hook_id:
            name = bp["name"].replace("LeadLock ", "LeadLock ").split(" - ")[0]
            h = must(call("POST", "/hooks", ({"name": name, "teamId": TEAM, "typeName": "gateway-mailhook"} if mail else
                                            {"name": name, "teamId": TEAM, "typeName": "gateway-webhook",
                                             "method": False, "headers": False, "stringify": False}), tok),
                     "create webhook")["hook"]
            hook_id = h["id"]
            print(f"created webhook '{name}' id {hook_id}")
        h = must(call("GET", f"/hooks/{hook_id}", tok=tok), "read webhook")["hook"]
        hook_url = (h.get("url") or f"{h['udid']}@hook.us2.make.com") if mail else (
            h.get("url") or f"https://hook.us2.make.com/{h['udid']}")
        flow[0]["parameters"]["hook"] = hook_id

    sched = json.loads(a.schedule) if a.schedule else ({"type": "immediately"} if hook_url else {"type": "on-demand"})
    body = {"blueprint": json.dumps(bp, separators=(",", ":")), "scheduling": json.dumps(sched)}
    if a.scenario_id:
        sc = must(call("PATCH", f"/scenarios/{a.scenario_id}?confirmed=true", body, tok), "update scenario")["scenario"]
        print(f"updated scenario {sc['id']} '{sc['name']}' (active: {sc.get('isActive')})")
    else:
        body["teamId"] = TEAM
        sc = must(call("POST", "/scenarios?confirmed=true", body, tok), "create scenario")["scenario"]
        print(f"created scenario {sc['id']} '{sc['name']}' (OFF until you switch it on)")
    print(f"scheduling: {json.dumps(sched)}")
    if hook_url:
        print(f"webhook URL: {hook_url}" if not hook_url.count("@") else
              "Make email address created. Read it in Make (Webhooks) and keep it private; it is not printed here.")


if __name__ == "__main__":
    main()
