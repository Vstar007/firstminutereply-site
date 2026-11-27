"""One-time setup for step 2.1: create LeadLock's Airtable tables from automation/leadlock/airtable-schema.md.

Uses a TEMPORARY token with only schema.bases:read + schema.bases:write on the LeadLock base. The token
is typed hidden (never shown, never saved). Delete that token in Airtable as soon as this finishes.

  python scripts/leadlock_airtable_setup.py --dry-run     # show the plan; no token, no changes
  python scripts/leadlock_airtable_setup.py               # prompts for the temporary token, then builds

What it does (and never does):
- An existing `Leads` table that isn't LeadLock's (no `dedupe_key` field) is renamed to `Leads (old)`.
  Its records stay. Other tables (e.g. Prospects) are not touched.
- Creates `Clients`, `Errors` and `Leads`; if one already exists, only adds its missing fields.
- Never deletes or edits records, fields or tables.
- Airtable's API can't create Formula or Created-time fields; it prints the 3 you add by hand.
Standard library only.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SCHEMA_DOC = Path(__file__).resolve().parents[1] / "automation" / "leadlock" / "airtable-schema.md"
API = "https://api.airtable.com/v0"
ORDER = ["Clients", "Errors", "Leads"]   # Clients first: Leads links to it
OLD_NAME = "Leads (old)"


def parse_schema():
    """{table: [(field, type_text), ...]} in document order."""
    tables, current = {}, None
    for line in SCHEMA_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"## Table `(\w+)`", line)
        if m:
            current = tables.setdefault(m.group(1), [])
            continue
        if line.startswith("## "):
            current = None
        if current is not None and line.startswith("| `"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            for name in re.findall(r"`([a-z_]+)`", cells[0]):
                current.append((name, cells[1]))
    return tables


def field_spec(name, type_text, table_ids):
    """Airtable field JSON, or None when the API can't create this type (added by hand)."""
    t = type_text
    if t.startswith("Formula") or t.startswith("Created time"):
        return None
    if t.startswith("Single line text"):
        return {"name": name, "type": "singleLineText"}
    if t.startswith("Long text"):
        return {"name": name, "type": "multilineText"}
    if t.startswith("Email"):
        return {"name": name, "type": "email"}
    if t.startswith("Phone"):
        return {"name": name, "type": "phoneNumber"}
    if t.startswith("Checkbox"):
        return {"name": name, "type": "checkbox", "options": {"icon": "check", "color": "greenBright"}}
    if t.startswith("Number"):
        return {"name": name, "type": "number", "options": {"precision": 0}}
    if t.startswith("Currency"):
        return {"name": name, "type": "currency", "options": {"precision": 0, "symbol": "$"}}
    if t.startswith("Single select"):
        choices = re.findall(r"`([^`]+)`", t)
        return {"name": name, "type": "singleSelect", "options": {"choices": [{"name": c} for c in choices]}}
    if t.startswith("Link to"):
        target = re.findall(r"`([^`]+)`", t)[0]
        return {"name": name, "type": "multipleRecordLinks",
                "options": {"linkedTableId": table_ids.get(target, f"<id of {target}>")}}
    raise SystemExit(f"FAIL: unknown type for {name}: {t!r} - update this script")


def manual_fields(schema):
    out = []
    for table, fields in schema.items():
        for name, t in fields:
            if t.startswith("Formula"):
                formula = re.findall(r"`([^`]+)`", t)[0]
                out.append(f"{table} -> {name}: field type Formula, formula:\n      {formula}")
            elif t.startswith("Created time"):
                out.append(f"{table} -> {name}: field type Created time")
    return out


def call(token, url, method="GET", body=None):
    req = urllib.request.Request(url, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def must(status, data, what):
    if status != 200:
        sys.exit(f"FAIL: {what}: HTTP {status}: {data}")
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the plan only; no token, no changes")
    ap.add_argument("--base", help="base id (app...). Default: the only base the token can reach")
    a = ap.parse_args()
    schema = parse_schema()
    assert set(ORDER) == set(schema), f"schema tables {list(schema)} != {ORDER}"

    if a.dry_run:
        for table in ORDER:
            specs = [field_spec(n, t, {}) for n, t in schema[table]]
            made = [s for s in specs if s]
            print(f"{table}: {len(made)} fields via the API (primary: {made[0]['name']})")
            for s in made:
                extra = s.get("options", {}).get("choices")
                print(f"   {s['name']:22} {s['type']}" + (f"  {[c['name'] for c in extra]}" if extra else ""))
        print("By hand afterwards:\n  - " + "\n  - ".join(manual_fields(schema)))
        print("An existing non-LeadLock 'Leads' table would be renamed to 'Leads (old)'.")
        return

    token = os.environ.get("AIRTABLE_SETUP_TOKEN") or getpass.getpass(
        "Paste the TEMPORARY Airtable setup token (hidden; not saved): ").strip()
    if not token:
        sys.exit("FAIL: nothing entered")

    base = a.base
    if not base:
        bases = must(*call(token, f"{API}/meta/bases"), "list bases")["bases"]
        if len(bases) != 1:
            sys.exit(f"FAIL: the token reaches {len(bases)} bases; limit it to the LeadLock base, or pass --base app...")
        base = bases[0]["id"]
        print(f"Base: {bases[0]['name']} ({base})")

    def tables():
        return {t["name"]: t for t in must(*call(token, f"{API}/meta/bases/{base}/tables"), "read tables")["tables"]}

    have = tables()
    # 1) Move an old, non-LeadLock Leads table out of the way (records kept).
    old = have.get("Leads")
    if old and "dedupe_key" not in {f["name"] for f in old["fields"]}:
        if OLD_NAME in have:
            sys.exit(f"FAIL: both 'Leads' and '{OLD_NAME}' exist; rename one by hand, then run again")
        must(*call(token, f"{API}/meta/bases/{base}/tables/{old['id']}", "PATCH", {"name": OLD_NAME}),
             "rename the old Leads table")
        print(f"  renamed old 'Leads' table to '{OLD_NAME}' (its {len(old['fields'])} fields and records are kept)")
        have = tables()

    # 2) Create each table, or add only its missing fields.
    for table in ORDER:
        ids = {n: t["id"] for n, t in have.items()}
        specs = [s for s in (field_spec(n, t, ids) for n, t in schema[table]) if s]
        if table not in have:
            data = must(*call(token, f"{API}/meta/bases/{base}/tables", "POST",
                              {"name": table, "fields": specs}), f"create table {table}")
            print(f"  created table {table} with {len(data['fields'])} fields")
        else:
            existing = {f["name"] for f in have[table]["fields"]}
            added = 0
            for s in specs:
                if s["name"] in existing:
                    continue
                must(*call(token, f"{API}/meta/bases/{base}/tables/{have[table]['id']}/fields", "POST", s),
                     f"add {table}.{s['name']}")
                added += 1
            print(f"  table {table} already existed: added {added} missing field(s)")
        have = tables()

    print("\nDONE. Now, by hand in Airtable (the API can't create these):\n  - " + "\n  - ".join(manual_fields(schema)))
    print("Then DELETE the temporary setup token, and run: python scripts/leadlock_verify.py airtable")


if __name__ == "__main__":
    main()
