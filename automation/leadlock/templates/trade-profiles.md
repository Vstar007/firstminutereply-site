# Trade profiles

LeadLock's AI reply works for any trade. Four fields on the client's row in Airtable `Clients` tell it what matters for that trade. Leave all four blank for HVAC and plumbing; it then uses the original HVAC and plumbing rules.

Copy the block for the client's trade into their row, then set `trade` too. Edit the wording to match how that contractor talks. No code change or redeploy is needed. The next lead uses it.

The gas smell and carbon monoxide rule (leave the home, call 911 or the gas company) always applies, whatever the trade.

Write the values as plain lists. Don't use double quotes or semicolons; they get turned into other characters.

## Roofing
- **trade:** roofing
- **urgent_signals:** water coming through the ceiling, a hole or missing section of roof, storm or hail damage with an active leak, or a tree on the roof
- **soon_signals:** missing or loose shingles, a small leak that only shows in heavy rain, or damaged flashing or gutters
- **job_examples:** Roof Leak, Hail Damage Inspection, Shingle Repair or Roof Replacement
- **safety_rule:** if the lead mentions a sagging ceiling or downed power lines, tell them to stay out of that room or area and call 911 if lines are down.

## Electrical
- **trade:** electrical
- **urgent_signals:** sparking, burning smell from an outlet or panel, a whole house or half the house without power, a breaker that trips right away, or water near wiring
- **soon_signals:** outlets or lights that stopped working, flickering lights, or a breaker that trips now and then
- **job_examples:** Outlet Repair, Panel Upgrade, EV Charger Install or Lighting Install
- **safety_rule:** if the lead mentions sparks, smoke or a burning smell, tell them to turn off power at the main breaker only if it is safe, keep away, and call 911 if there is smoke or fire.

## Garage doors
- **trade:** garage door
- **urgent_signals:** a car stuck inside or outside, a door that won't close and leaves the house open, a broken spring, or a door off its track
- **soon_signals:** a noisy or slow door, an opener that works only sometimes, or a damaged panel
- **job_examples:** Broken Spring, Opener Repair, Door Off Track or New Garage Door
- **safety_rule:** if a spring is broken or the door is off its track, tell them not to try to open or move the door by hand.

## Water damage and restoration
- **trade:** water damage restoration
- **urgent_signals:** standing water inside, a burst pipe, water through the ceiling, a sewage backup, or a flooded basement
- **soon_signals:** a damp or stained ceiling or wall, a musty smell, or mold they can see
- **job_examples:** Water Extraction, Flood Cleanup, Mold Inspection or Sewage Cleanup
- **safety_rule:** if there is standing water near outlets or appliances, tell them to stay out of the water and shut off power only if they can reach the panel without touching water.

## Pest control
- **trade:** pest control
- **urgent_signals:** a wasp or hornet nest near a door, bees inside the house, a rodent inside the living space, or bed bugs
- **soon_signals:** ants or spiders showing up often, signs of mice in the garage, or termite signs
- **job_examples:** Wasp Nest Removal, Rodent Control, Termite Inspection or General Pest Service
- **safety_rule:** if someone has been stung and has trouble breathing or swelling of the face or throat, tell them to call 911 first.

## Appliance repair
- **trade:** appliance repair
- **urgent_signals:** a fridge or freezer not cooling with food inside, a washer leaking onto the floor, or a gas range or dryer that smells of gas
- **soon_signals:** a dishwasher that won't drain, a dryer that doesn't heat, or an oven that won't hold temperature
- **job_examples:** Refrigerator Repair, Washer Leak, Dryer Not Heating or Oven Repair
- **safety_rule:** if an appliance is sparking or smoking, tell them to unplug it or turn off its breaker only if it is safe.
