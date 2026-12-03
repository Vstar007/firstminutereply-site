"""Store LeadLock's keys in Windows Credential Manager (encrypted, tied to your Windows login).

Keys are typed with hidden input: never shown on screen, never in PowerShell history, never in a file.
The check scripts (leadlock_verify.py) read them from here automatically.

  python scripts/leadlock_secrets.py set anthropic      # prompts for the key, hidden
  python scripts/leadlock_secrets.py list               # names + dates only, never values
  python scripts/leadlock_secrets.py status             # PASS if every key is present and < 90 days old
  python scripts/leadlock_secrets.py rotated anthropic  # record that the key was just rotated
  python scripts/leadlock_secrets.py delete anthropic

Needs: pip install --user keyring   (uses Windows Credential Manager automatically)
The master copy of every key stays in your password manager (Bitwarden); this is only the PC copy.
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import sys

try:
    import keyring
except ImportError:  # pragma: no cover
    sys.exit("FAIL: the keyring package is missing. Run:  python -m pip install --user keyring")

SERVICE = "LeadLock"
ROTATE_DAYS = 90
KEYS = {
    # name: (what it is, needed from step)
    "anthropic": ("Anthropic API key 'LeadLock Make'", "0.1"),
    "airtable": ("Airtable token 'LeadLock Make' (3 scopes, LeadLock base)", "0.1"),
    "twilio_account_sid": ("Twilio Account SID (AC...)", "1.1"),
    "twilio_api_key": ("Twilio API key SID (SK...)", "1.1"),
    "twilio_api_secret": ("Twilio API key secret", "1.1"),
    "resend": ("Resend API key 'LeadLock Make' (Sending access, firstminutereply.com)", "1.5"),
    # SendGrid was replaced by Resend at step 1.5; remove its old entry with: delete sendgrid
    "internal_key": ("fmr_config internal_key", "2.3"),
    "make_api_token": ("Make API token 'LeadLock deploy' (scenarios + webhooks only)", "3.2"),
    "twilio_inbound_token": ("fmr_config twilio_inbound_token", "2.3"),
}
NO_ROTATION = {"twilio_account_sid"}  # an ID, not a secret


def _date_name(name: str) -> str:
    return f"{name}__set_on"   # a separate, non-secret entry holding the date


def _get_date(service: str, name: str):
    raw = keyring.get_password(service, _date_name(name))
    try:
        return dt.date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def cmd_set(a):
    if a.name not in KEYS:
        sys.exit(f"Unknown key name '{a.name}'. Use one of: {', '.join(KEYS)}")
    what, _ = KEYS[a.name]
    print(f"Paste the {what}. Nothing will show while you paste; press Enter when done.")
    value = getpass.getpass("Key: ").strip()
    if not value:
        sys.exit("FAIL: nothing was entered; nothing saved.")
    again = getpass.getpass("Paste it once more to confirm: ").strip()
    if again != value:
        sys.exit("FAIL: the two entries didn't match; nothing saved.")
    keyring.set_password(a.service, a.name, value)
    keyring.set_password(a.service, _date_name(a.name), dt.date.today().isoformat())
    print(f"PASS: saved '{a.name}' in Windows Credential Manager ({len(value)} characters).")


def cmd_rotated(a):
    if keyring.get_password(a.service, a.name) is None:
        sys.exit(f"FAIL: '{a.name}' isn't saved yet; run: set {a.name}")
    keyring.set_password(a.service, _date_name(a.name), dt.date.today().isoformat())
    print(f"PASS: recorded {dt.date.today().isoformat()} as the rotation date for '{a.name}'.")


def cmd_delete(a):
    for n in (a.name, _date_name(a.name)):
        try:
            keyring.delete_password(a.service, n)
        except keyring.errors.PasswordDeleteError:
            pass
    print(f"Deleted '{a.name}' from Windows Credential Manager (if it was there).")


def rows(service):
    today = dt.date.today()
    for name, (what, step) in KEYS.items():
        present = keyring.get_password(service, name) is not None
        set_on = _get_date(service, name)
        age = (today - set_on).days if set_on else None
        due = None if name in NO_ROTATION or set_on is None else ROTATE_DAYS - age
        yield name, what, step, present, set_on, due


def cmd_list(a):
    print(f"{'key':22} {'saved':6} {'set on':11} {'rotate in':10} what")
    for name, what, step, present, set_on, due in rows(a.service):
        due_txt = "-" if due is None else (f"{due} days" if due >= 0 else f"OVERDUE {-due}d")
        print(f"{name:22} {'yes' if present else 'no':6} {str(set_on or '-'):11} {due_txt:10} {what} (from step {step})")


def cmd_status(a):
    problems = []
    for name, what, step, present, set_on, due in rows(a.service):
        if a.step and step > a.step:
            continue
        if not present:
            problems.append(f"{name} not saved (needed from step {step})")
        elif due is not None and due < 0:
            problems.append(f"{name} is {-due} days overdue for rotation")
        elif due is not None and due <= 14:
            print(f"  note: {name} is due for rotation in {due} days")
    for p in problems:
        print("  FAIL", p)
    print(("PASS: every key is saved and none is overdue" if not problems else
           "FAIL: fix the items above") + (f" (keys needed up to step {a.step})" if a.step else ""))
    sys.exit(1 if problems else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--service", default=SERVICE, help=argparse.SUPPRESS)  # test-only override
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c, fn in (("set", cmd_set), ("rotated", cmd_rotated), ("delete", cmd_delete)):
        p = sub.add_parser(c)
        p.add_argument("name")
        p.set_defaults(fn=fn)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    p = sub.add_parser("status")
    p.add_argument("--step", help="only check keys needed up to this step, e.g. 0.1")
    p.set_defaults(fn=cmd_status)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
