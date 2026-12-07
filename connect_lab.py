"""
Final step of the second import round. Run this AFTER importing files 12-36.

Ties the imported pieces together, which CSV import cannot do:
  1. Mounts each site's 3 devices in that site's rack (U40, U38, U36)
  2. Cables at each site: router <-> core <-> access, and the internet
     circuit into the router's WAN port
  3. Links the VPN profile to its phase 1 and phase 2 policies
  4. Creates VPN tunnel endpoints (spokes SFO1, LAX1; hub NYC1) and
     attaches them to the two tunnels

Safe to run more than once: anything already done is skipped.
Run from the nautobot-docker folder:  py connect_lab.py
"""
from pathlib import Path

import pynautobot

SITES = ["SFO1", "LAX1", "NYC1"]
RACK_POSITION = {"rtr01": 40, "core01": 38, "acc01": 36}
SITE_BLOCK = {"SFO1": "10.1.0.0/16", "LAX1": "10.2.0.0/16", "NYC1": "10.3.0.0/16"}
HUB = "NYC1"
TUNNELS = {"SFO1-to-NYC1": "SFO1", "LAX1-to-NYC1": "LAX1"}


def read_token():
    env = {}
    for line in Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env["NAUTOBOT_SUPERUSER_API_TOKEN"]


nb = pynautobot.api("http://localhost:8080", token=read_token())
active = nb.extras.statuses.get(name="Active")


def step(title):
    print(f"\n== {title}")


def safe(label, func):
    """Run one change; report Nautobot's error instead of stopping the script."""
    try:
        func()
    except pynautobot.RequestError as err:
        print(f"! {label}: Nautobot refused the change: {err.error}")


# 1. Rack the devices --------------------------------------------------------
step("Mounting devices in racks")
for site in SITES:
    rack = nb.dcim.racks.get(name=f"{site}-R01")
    if rack is None:
        print(f"! {site}-R01 not found; import 16_racks.csv first")
        continue
    for suffix, position in RACK_POSITION.items():
        name = f"{site.lower()}-{suffix}"
        device = nb.dcim.devices.get(name=name)
        if device is None:
            print(f"! {name} not found")
            continue
        if device.rack and device.rack.id == rack.id:
            print(f"= {name} already in {rack.name} U{device.position}")
            continue

        def mount(device=device, rack=rack, position=position):
            device.rack = rack.id
            device.position = position
            device.face = "front"
            device.save()
            print(f"+ {device.name} -> {rack.name} U{position}")

        safe(name, mount)


# 2. Cables ------------------------------------------------------------------
def cable(a, b, cable_type, a_type="dcim.interface", b_type="dcim.interface", label=""):
    if getattr(a, "cable", None) or getattr(b, "cable", None):
        print(f"= {label} already cabled")
        return

    def create():
        nb.dcim.cables.create(
            termination_a_type=a_type,
            termination_a_id=a.id,
            termination_b_type=b_type,
            termination_b_id=b.id,
            status=nb.extras.statuses.get(name="Connected").id,
            type=cable_type,
        )
        print(f"+ {label} ({cable_type})")

    safe(label, create)


step("Cabling devices and circuits")
for site in SITES:
    s = site.lower()
    rtr_lan = nb.dcim.interfaces.get(device=f"{s}-rtr01", name="GigabitEthernet0/0/1")
    rtr_wan = nb.dcim.interfaces.get(device=f"{s}-rtr01", name="GigabitEthernet0/0/0")
    core_e1 = nb.dcim.interfaces.get(device=f"{s}-core01", name="Ethernet1")
    core_e2 = nb.dcim.interfaces.get(device=f"{s}-core01", name="Ethernet2")
    acc_up = nb.dcim.interfaces.get(device=f"{s}-acc01", name="TenGigabitEthernet1/1/1")
    if None in (rtr_lan, rtr_wan, core_e1, core_e2, acc_up):
        print(f"! {site}: an interface is missing; skipped")
        continue
    cable(rtr_lan, core_e1, "cat6", label=f"{s}-rtr01 Gi0/0/1 <-> {s}-core01 Ethernet1")
    cable(core_e2, acc_up, "mmf-om4", label=f"{s}-core01 Ethernet2 <-> {s}-acc01 Te1/1/1")

    circuit = nb.circuits.circuits.get(cid=f"ACME-{site}-INET-01")
    term = nb.circuits.circuit_terminations.get(circuit=circuit.id, term_side="A") if circuit else None
    if term is None:
        print(f"! {site}: internet circuit termination not found; skipped")
        continue
    cable(term, rtr_wan, "smf", a_type="circuits.circuittermination",
          label=f"ACME-{site}-INET-01 <-> {s}-rtr01 Gi0/0/0")


# 3. VPN profile policies ----------------------------------------------------
# Nautobot 3.1.8's API rejects creating these links (a server-side bug:
# "unexpected keyword arguments: '_custom_field_data'"), so this step only
# checks them and tells you how to add them in the web UI instead.
step("Checking VPN profile policies")
profile = nb.vpn.vpn_profiles.get(name="Site-to-Site IPsec")
p1 = nb.vpn.vpn_phase_1_policies.get(name="IKEv2-AES256-SHA256")
p2 = nb.vpn.vpn_phase_2_policies.get(name="ESP-AES256-SHA256")
if None in (profile, p1, p2):
    print("! VPN profile or policies not found; import files 21-23 first")
else:
    has1 = list(nb.vpn.vpn_profile_phase_1_policy_assignments.filter(vpn_profile=profile.id, vpn_phase1_policy=p1.id))
    has2 = list(nb.vpn.vpn_profile_phase_2_policy_assignments.filter(vpn_profile=profile.id, vpn_phase2_policy=p2.id))
    if has1 and has2:
        print(f"= {profile.name} already uses both policies")
    else:
        print(f"- Add the policies in the web UI: VPN > VPN Profiles > {profile.name} > Edit,")
        print(f"  then add {p1.name} under Phase 1 policies and {p2.name} under Phase 2 policies, and Save.")


# 4. VPN tunnel endpoints ----------------------------------------------------
step("Creating VPN tunnel endpoints")
roles = {name: nb.extras.roles.get(name=name) for name in ("Hub", "Spoke")}


def make_endpoint(site, role_name):
    device = nb.dcim.devices.get(name=f"{site.lower()}-rtr01")
    block = nb.ipam.prefixes.get(prefix=SITE_BLOCK[site])
    return nb.vpn.vpn_tunnel_endpoints.create(
        device=device.id,
        source_fqdn=f"{device.name}.example.com",
        role=roles[role_name].id if roles[role_name] else None,
        vpn_profile=profile.id if profile else None,
        protected_prefixes=[block.id] if block else [],
    )


for tunnel_name, spoke in TUNNELS.items():
    tunnel = nb.vpn.vpn_tunnels.get(name=tunnel_name)
    if tunnel is None:
        print(f"! Tunnel {tunnel_name} not found; import 25_vpn_tunnels.csv first")
        continue
    if tunnel.endpoint_a and tunnel.endpoint_z:
        print(f"= {tunnel_name} already has both endpoints")
        continue

    def attach(tunnel=tunnel, spoke=spoke):
        a = make_endpoint(spoke, "Spoke")
        z = make_endpoint(HUB, "Hub")
        tunnel.endpoint_a = a.id
        tunnel.endpoint_z = z.id
        tunnel.save()
        print(f"+ {tunnel.name}: {spoke.lower()}-rtr01 (spoke) <-> {HUB.lower()}-rtr01 (hub)")

    safe(tunnel_name, attach)

print("\nDone. Re-running is safe; finished items show as '='.")
