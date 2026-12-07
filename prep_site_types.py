"""
Step 1 of the second import round. Run this BEFORE importing files 12-36.

Lets "Site" locations hold racks, rack groups, power panels, VM clusters and
circuit terminations, in addition to the devices, prefixes and VLANs they
already allow. Without this, those imports fail with an error like
"Racks may not associate to locations of type Site".

Safe to run more than once.
Run from the nautobot-docker folder:  py prep_site_types.py
"""
from pathlib import Path

import pynautobot

NEEDED = [
    "dcim.device",
    "ipam.prefix",
    "ipam.vlan",
    "dcim.rackgroup",
    "dcim.rack",
    "dcim.powerpanel",
    "virtualization.cluster",
    "circuits.circuittermination",
]


def read_token():
    env = {}
    for line in Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env["NAUTOBOT_SUPERUSER_API_TOKEN"]


nb = pynautobot.api("http://localhost:8080", token=read_token())
site = nb.dcim.location_types.get(name="Site")
current = set(site.content_types or [])
missing = [ct for ct in NEEDED if ct not in current]

if not missing:
    print("Site location type already allows everything needed. Nothing to do.")
else:
    site.content_types = sorted(current | set(NEEDED))
    site.save()
    print("Added to Site location type:", ", ".join(missing))
