"""Build one landing page per extra trade from index.html (roofing.html, electrical.html, ...).

The homepage covers every trade. Each trade page is the same page with that trade's wording,
example job value and urgent jobs, and its business type picked in the form. Run it again after any
change to index.html:  python scripts/build_trade_pages.py
GitHub Pages serves roofing.html at firstminutereply.com/roofing too.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HVAC = "HVAC &amp; Plumbing"

TRADES = {
    "roofing": dict(
        eyebrow="Roofing Contractors",
        title="Roofing", plural="roofing contractors", option="Roofing",
        job=9000, job_text="roofing",
        urgent="For roofing, a leak coming through the ceiling, storm or hail damage and a tree on the roof are flagged first and can ring your phone. A sagging ceiling? The reply tells them to stay out of that room.",
        worker="A roofer is up on a roof. A crew lead is tearing off shingles. An estimator is driving to the next inspection.",),
    "electrical": dict(
        eyebrow="Electricians",
        title="Electricians", plural="electricians", option="Electrical",
        job=1200, job_text="electrical",
        urgent="For electrical, sparks or a burning smell, half the house without power and a breaker that trips right away are flagged first and can ring your phone. Smoke or sparks? The reply tells them to keep away and call 911 if there is smoke or fire.",
        worker="An electrician is in an attic pulling wire. Another is working in a live panel. The office line is ringing in a truck nobody is sitting in.",),
    "garage-doors": dict(
        eyebrow="Garage Door Companies",
        title="Garage Door Companies", plural="garage door companies", option="Garage Door",
        job=700, job_text="garage door",
        urgent="For garage doors, a car stuck inside, a door that won't close and a broken spring are flagged first and can ring your phone. Broken spring? The reply tells them not to lift the door by hand.",
        worker="A tech is on a ladder swapping a spring. Another is wiring an opener. The phone rings with someone whose car is stuck inside.",),
    "water-damage": dict(
        eyebrow="Water Damage &amp; Restoration Companies",
        title="Water Damage &amp; Restoration", plural="water damage and restoration companies", option="Water Damage Restoration",
        job=4500, job_text="water damage",
        urgent="For water damage, standing water, a burst pipe, a flooded basement and a sewage backup are flagged first and can ring your phone. Water near outlets? The reply tells them to stay out of it.",
        worker="A crew is pulling wet carpet in one basement while the next flooded basement is calling. The first company to answer usually gets the job.",),
    "pest-control": dict(
        eyebrow="Pest Control Companies",
        title="Pest Control", plural="pest control companies", option="Pest Control",
        job=600, job_text="pest control",
        urgent="For pest control, a wasp nest by the door, bees inside and rodents in the living space are flagged first and can ring your phone. A sting with trouble breathing? The reply tells them to call 911 first.",
        worker="A tech is in a crawl space. Another is treating a yard. The phone rings with someone who just found a wasp nest by the front door.",),
}


def sub(page: str, old: str, new: str) -> str:
    if old not in page:
        sys.exit(f"FAIL: index.html changed, can't find: {old[:70]!r}. Update scripts/build_trade_pages.py.")
    return page.replace(old, new)


def build(slug: str, t: dict, home: str) -> str:
    p, yr = home, t["job"] * 12
    p = sub(p, "Instant Lead Replies for Home Service Contractors in Colorado Springs", f"Instant Lead Replies for {t['title']} in Colorado Springs")
    p = sub(p, "For home service contractors in Colorado Springs: HVAC, plumbing, roofing, electrical and more.", f"For {t['plural']} in Colorado Springs.")
    p = sub(p, "For Home Service Contractors</p>", f"For {t['eyebrow']}</p>")
    p = sub(p, "Built for home service trades</li>", f"Built for {t['plural']}</li>")
    p = sub(p, "Say your average job is worth $1,800", f"Say your average {t['job_text']} job is worth ${t['job']:,}")
    p = sub(p, "<span>$1,800 avg. job</span>", f"<span>${t['job']:,} avg. job</span>")
    p = sub(p, 'data-target="21600" data-prefix="$" data-suffix="/yr">$21,600/yr',
            f'data-target="{yr}" data-prefix="$" data-suffix="/yr">${yr:,}/yr')
    p = sub(p, "No heat, a roof leak, a sparking outlet or a flooded basement is flagged first and can ring your phone. A gas smell? The reply tells them to get safe and call 911 first.", t["urgent"])
    p = sub(p, "A contractor is on a job. A roofer is up on a roof. An HVAC tech is driving between calls.", t["worker"])
    p = sub(p, "to help home service contractors answer", f"to help {t['plural']} answer")
    p = sub(p, "web form, Facebook lead and missed call, for home service contractors.", f"web form, Facebook lead and missed call, for {t['plural']}.")
    p = sub(p, f'<option value="{t["option"]}">', f'<option value="{t["option"]}" selected>')
    p = p.replace('<a href="#top" class="logo">', '<a href="index.html" class="logo">', 1)
    if "\u2014" in p or "\u2013" in p:
        sys.exit(f"FAIL: {slug}.html has an em or en dash")
    return p


def main():
    home = (ROOT / "index.html").read_text(encoding="utf-8")
    for slug, t in TRADES.items():
        (ROOT / f"{slug}.html").write_text(build(slug, t, home), encoding="utf-8", newline="")
        print(f"OK  {slug}.html")


if __name__ == "__main__":
    main()
