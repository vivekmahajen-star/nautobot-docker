"""
Round 3: connect the data that is still standing on its own.

  IPAM      prefixes -> their VLAN, site, RIR, VRF and tenant
  Switching access-switch ports carry VLANs (access port + trunk to the core)
  Routing   VRFs CORP and GUEST on every router; MPLS circuit cabled into a new
            router port Gi0/0/2
  Power     each core switch gets two power supplies, cabled to rack feeds A and B
  Servers   NYC1 Servers VLAN 30 + 10.3.30.0/24; each VM gets an IP and primary IP
  Wireless  a wireless controller at NYC1, one access point per site cabled to the
            access switch, Wi-Fi networks and radio profiles assigned to the APs,
            data rates attached to the radio profiles
  Tenancy   every device and prefix belongs to Corporate IT

Safe to run more than once: anything already done is skipped ("=").
Run from the nautobot-docker folder:  py link_everything.py
"""
from pathlib import Path

import pynautobot

SITES = {"SFO1": 1, "LAX1": 2, "NYC1": 3}
VLANS = {10: "Users", 20: "Voice", 99: "Management"}
SUBNET_FOR_VLAN = {10: 10, 20: 20, 99: 255}


def read_token():
    env = {}
    for line in Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env["NAUTOBOT_SUPERUSER_API_TOKEN"]


nb = pynautobot.api("http://localhost:8080", token=read_token())
active = nb.extras.statuses.get(name="Active")
corp_it = nb.tenancy.tenants.get(name="Corporate IT")
glob = nb.ipam.namespaces.get(name="Global")
counts = {"+": 0, "=": 0, "!": 0}


def say(mark, text):
    counts[mark] += 1
    print(f"{mark} {text}")


def safe(label, func):
    try:
        func()
    except pynautobot.RequestError as err:
        say("!", f"{label}: Nautobot refused the change: {err.error}")
    except AttributeError as err:
        say("!", f"{label}: something it needs is missing ({err})")


def step(title):
    print(f"\n== {title}")


def ref_id(value):
    """ID of a related object, whether the API gave a record or nothing."""
    return getattr(value, "id", None) if value else None


def plain(value):
    """Turn what the API returned into something comparable: an ID, a choice value, or the value itself."""
    if isinstance(value, dict):
        return value.get("value", value.get("id"))
    if hasattr(value, "id"):
        return value.id
    if hasattr(value, "value"):
        return value.value
    return value


def set_fields(record, label, **fields):
    """Update only the fields that differ, then save once."""
    changed = {}
    for key, want in fields.items():
        have = getattr(record, key, None)
        if isinstance(want, list):
            have_list = sorted(plain(v) for v in (have or []))
            if have_list != sorted(want):
                changed[key] = want
        elif plain(have) != want:
            changed[key] = want
    if not changed:
        say("=", f"{label} already set")
        return
    for key, want in changed.items():
        setattr(record, key, want)
    record.save()
    say("+", f"{label}: set {', '.join(changed)}")


def get_or_create(endpoint, label, lookup, **create):
    found = endpoint.get(**lookup)
    if found:
        say("=", f"{label} exists")
        return found
    obj = endpoint.create(**lookup, **create)
    say("+", f"{label} created")
    return obj


def cable(a, a_type, b, b_type, cable_type, label):
    if getattr(a, "cable", None) or getattr(b, "cable", None):
        say("=", f"{label} already cabled")
        return
    nb.dcim.cables.create(termination_a_type=a_type, termination_a_id=a.id,
                          termination_b_type=b_type, termination_b_id=b.id,
                          status=nb.extras.statuses.get(name="Connected").id, type=cable_type)
    say("+", f"{label} cabled ({cable_type})")


def link_exists(endpoint, **filters):
    return bool(list(endpoint.filter(**filters)))


# 0. Let Site locations hold a wireless controller --------------------------
step("Allowing controllers at Site locations")
site_type = nb.dcim.location_types.get(name="Site")
current = sorted(site_type.content_types or [])
if "dcim.controller" in current:
    say("=", "Site already allows controllers")
else:
    site_type.content_types = current + ["dcim.controller"]
    site_type.save()
    say("+", "Site now allows controllers")

# Lookups used below
locations = {s: nb.dcim.locations.get(name=s) for s in SITES}
vlan_by_desc = {v.description: v for v in nb.ipam.vlans.all()}
vrf_corp = nb.ipam.vrfs.get(name="CORP")
vrf_guest = nb.ipam.vrfs.get(name="GUEST")

# 1. IPAM: prefixes to VLANs, sites, RIR, VRF, tenant -----------------------
step("Linking prefixes to VLANs, sites, RIR, VRF and tenant")
top = nb.ipam.prefixes.get(prefix="10.0.0.0/8")
rfc1918 = nb.ipam.rirs.get(name="RFC 1918")
if top and rfc1918:
    safe("10.0.0.0/8", lambda: set_fields(top, "10.0.0.0/8", rir=rfc1918.id, tenant=corp_it.id))

for site, n in SITES.items():
    loc = locations[site]
    block = nb.ipam.prefixes.get(prefix=f"10.{n}.0.0/16")
    if block:
        safe(block.prefix, lambda b=block: set_fields(b, b.prefix, tenant=corp_it.id))
        if not link_exists(nb.ipam.prefix_location_assignments, prefix=block.id, location=loc.id):
            safe(f"{block.prefix} -> {site}", lambda b=block: (
                nb.ipam.prefix_location_assignments.create(prefix=b.id, location=loc.id),
                say("+", f"{b.prefix} assigned to {site}")))
        else:
            say("=", f"{block.prefix} already at {site}")
    for vid, vname in VLANS.items():
        pfx = nb.ipam.prefixes.get(prefix=f"10.{n}.{SUBNET_FOR_VLAN[vid]}.0/24")
        vlan = vlan_by_desc.get(f"{site} {vname} VLAN")
        if not (pfx and vlan):
            say("!", f"{site} {vname}: prefix or VLAN missing")
            continue
        safe(pfx.prefix, lambda p=pfx, v=vlan: set_fields(p, f"{p.prefix} ({site} {vname})", vlan=v.id, tenant=corp_it.id))
        if not link_exists(nb.ipam.prefix_location_assignments, prefix=pfx.id, location=loc.id):
            safe(f"{pfx.prefix} -> {site}", lambda p=pfx: (
                nb.ipam.prefix_location_assignments.create(prefix=p.id, location=loc.id),
                say("+", f"{p.prefix} assigned to {site}")))
        if vrf_corp and not link_exists(nb.ipam.vrf_prefix_assignments, vrf=vrf_corp.id, prefix=pfx.id):
            safe(f"{pfx.prefix} -> CORP", lambda p=pfx: (
                nb.ipam.vrf_prefix_assignments.create(vrf=vrf_corp.id, prefix=p.id),
                say("+", f"{p.prefix} placed in VRF CORP")))

# 2. Devices: tenant, VRFs, VLANs on switch ports, MPLS port ----------------
step("Devices: tenant, VRFs, VLANs on ports, MPLS cabling")
for site, n in SITES.items():
    s = site.lower()
    for suffix in ("rtr01", "core01", "acc01"):
        dev = nb.dcim.devices.get(name=f"{s}-{suffix}")
        if dev:
            safe(dev.name, lambda d=dev: set_fields(d, f"{d.name} tenant", tenant=corp_it.id))

    rtr = nb.dcim.devices.get(name=f"{s}-rtr01")
    for vrf in (vrf_corp, vrf_guest):
        if rtr and vrf:
            if link_exists(nb.ipam.vrf_device_assignments, vrf=vrf.id, device=rtr.id):
                say("=", f"{rtr.name} already in VRF {vrf.name}")
            else:
                safe(f"{rtr.name} VRF {vrf.name}", lambda v=vrf: (
                    nb.ipam.vrf_device_assignments.create(vrf=v.id, device=rtr.id),
                    say("+", f"{rtr.name} added to VRF {v.name}")))

    users = vlan_by_desc.get(f"{site} Users VLAN")
    site_vlans = [vlan_by_desc.get(f"{site} {v} VLAN") for v in VLANS.values()]
    site_vlans = [v.id for v in site_vlans if v]
    user_port = nb.dcim.interfaces.get(device=f"{s}-acc01", name="GigabitEthernet1/0/1")
    if user_port and users:
        safe("user port", lambda p=user_port: set_fields(p, f"{s}-acc01 Gi1/0/1 access VLAN 10",
                                                         mode="access", untagged_vlan=users.id))
    for dev_name, if_name in ((f"{s}-acc01", "TenGigabitEthernet1/1/1"), (f"{s}-core01", "Ethernet2")):
        trunk = nb.dcim.interfaces.get(device=dev_name, name=if_name)
        if trunk and site_vlans:
            safe("trunk", lambda t=trunk, dn=dev_name, ifn=if_name: set_fields(
                t, f"{dn} {ifn} trunk VLANs 10/20/99", mode="tagged", tagged_vlans=site_vlans))

    if rtr:
        mpls_port = nb.dcim.interfaces.get(device=rtr.name, name="GigabitEthernet0/0/2")
        if mpls_port is None:
            mpls_port = nb.dcim.interfaces.create(device=rtr.id, name="GigabitEthernet0/0/2", type="1000base-t",
                                                  status=active.id, description="MPLS WAN (MetroNet)")
            say("+", f"{rtr.name} Gi0/0/2 created")
        circuit = nb.circuits.circuits.get(cid=f"MNT-{site}-MPLS-01")
        term = nb.circuits.circuit_terminations.get(circuit=circuit.id, term_side="A") if circuit else None
        if term:
            safe("MPLS cable", lambda t=term, p=mpls_port: cable(
                t, "circuits.circuittermination", p, "dcim.interface", "smf",
                f"MNT-{site}-MPLS-01 <-> {s}-rtr01 Gi0/0/2"))

# 3. Power: core switch PSUs to rack feeds ----------------------------------
step("Power: core switch power supplies to rack feeds A and B")
for site in SITES:
    core = nb.dcim.devices.get(name=f"{site.lower()}-core01")
    if not core:
        continue
    for psu, side in (("PSU1", "A"), ("PSU2", "B")):
        port = nb.dcim.power_ports.get(device=core.name, name=psu)
        if port is None:
            port = nb.dcim.power_ports.create(device=core.id, name=psu, type="iec-60320-c14", maximum_draw=350)
            say("+", f"{core.name} {psu} created")
        feed = nb.dcim.power_feeds.get(name=f"{site}-R01-Feed-{side}")
        if feed:
            safe("power cable", lambda f=feed, p=port, ps=psu, sd=side: cable(
                f, "dcim.powerfeed", p, "dcim.powerport", "power", f"{site}-R01 Feed {sd} <-> {core.name} {ps}"))

# 4. Servers: VLAN, prefix and IPs for the VMs ------------------------------
step("Servers: NYC1 server VLAN, subnet and VM IPs")
nyc = locations["NYC1"]
servers = vlan_by_desc.get("NYC1 Servers VLAN")
if servers is None:
    servers = nb.ipam.vlans.create(vid=30, name="Servers", status=active.id, location=nyc.id,
                                   tenant=corp_it.id, description="NYC1 Servers VLAN")
    say("+", "NYC1 VLAN 30 Servers created")
else:
    say("=", "NYC1 VLAN 30 Servers exists")
srv_pfx = get_or_create(nb.ipam.prefixes, "10.3.30.0/24", {"prefix": "10.3.30.0/24"},
                        namespace=glob.id, type="network", status=active.id, vlan=servers.id,
                        tenant=corp_it.id, description="NYC1 Servers")
if not link_exists(nb.ipam.prefix_location_assignments, prefix=srv_pfx.id, location=nyc.id):
    safe("server prefix site", lambda: (nb.ipam.prefix_location_assignments.create(prefix=srv_pfx.id, location=nyc.id),
                                        say("+", "10.3.30.0/24 assigned to NYC1")))
if vrf_corp and not link_exists(nb.ipam.vrf_prefix_assignments, vrf=vrf_corp.id, prefix=srv_pfx.id):
    safe("server prefix VRF", lambda: (nb.ipam.vrf_prefix_assignments.create(vrf=vrf_corp.id, prefix=srv_pfx.id),
                                       say("+", "10.3.30.0/24 placed in VRF CORP")))

for octet, vm_name in enumerate(["nyc1-dns01", "nyc1-dhcp01", "nyc1-nms01", "nyc1-git01"], start=11):
    vm = nb.virtualization.virtual_machines.get(name=vm_name)
    eth0 = nb.virtualization.interfaces.get(virtual_machine=vm_name, name="eth0") if vm else None
    if not (vm and eth0):
        say("!", f"{vm_name} or its eth0 missing")
        continue
    host = f"10.3.30.{octet}"
    ip = nb.ipam.ip_addresses.get(address=host)
    if ip is None:
        ip = nb.ipam.ip_addresses.create(address=f"{host}/24", namespace=glob.id, status=active.id, type="host",
                                         dns_name=f"{vm_name}.example.com", tenant=corp_it.id)
        say("+", f"{host} created")
    if not link_exists(nb.ipam.ip_address_to_interface, vm_interface=eth0.id, ip_address=ip.id):
        safe(f"{vm_name} IP", lambda i=ip, e=eth0: (nb.ipam.ip_address_to_interface.create(ip_address=i.id, vm_interface=e.id),
                                                   say("+", f"{host} on {vm_name} eth0")))
    safe(vm_name, lambda v=vm, i=ip: set_fields(v, f"{v.name} primary IPv4", primary_ip4=i.id))

# 5. Wireless: controller, APs, networks, radio profiles, data rates --------
step("Wireless: controller, access points, networks and radios")
rates = {(plain(r.standard), r.rate): r
         for r in nb.wireless.supported_data_rates.all()}
for profile_name, wanted in (("Office-5GHz", [("802.11ac", 866700), ("802.11ax", 1201000)]),
                             ("Office-2.4GHz", [("802.11n", 300000)])):
    profile = nb.wireless.radio_profiles.get(name=profile_name)
    ids = [rates[w].id for w in wanted if w in rates]
    if profile and ids:
        safe(profile_name, lambda p=profile, i=ids: set_fields(p, f"{p.name} data rates", supported_data_rates=i))

wlc = get_or_create(nb.dcim.controllers, "Controller NYC1-WLC01", {"name": "NYC1-WLC01"},
                    status=active.id, location=nyc.id, tenant=corp_it.id, capabilities=["wireless"],
                    description="Wireless LAN controller for all sites")
group = get_or_create(nb.dcim.controller_managed_device_groups, "Device group Campus APs", {"name": "Campus APs"},
                      controller=wlc.id, capabilities=["wireless"], tenant=corp_it.id,
                      description="Access points managed by NYC1-WLC01")
for net_name in ("Corp-WiFi", "Guest-WiFi"):
    net = nb.wireless.wireless_networks.get(name=net_name)
    if net and not link_exists(nb.wireless.controller_managed_device_group_wireless_network_assignments,
                               controller_managed_device_group=group.id, wireless_network=net.id):
        safe(net_name, lambda w=net: (nb.wireless.controller_managed_device_group_wireless_network_assignments.create(
            controller_managed_device_group=group.id, wireless_network=w.id), say("+", f"{w.name} broadcast by Campus APs")))
    elif net:
        say("=", f"{net_name} already on Campus APs")
for profile_name in ("Office-5GHz", "Office-2.4GHz"):
    prof = nb.wireless.radio_profiles.get(name=profile_name)
    if prof and not link_exists(nb.wireless.controller_managed_device_group_radio_profile_assignments,
                                controller_managed_device_group=group.id, radio_profile=prof.id):
        safe(profile_name, lambda p=prof: (nb.wireless.controller_managed_device_group_radio_profile_assignments.create(
            controller_managed_device_group=group.id, radio_profile=p.id), say("+", f"{p.name} used by Campus APs")))
    elif prof:
        say("=", f"{profile_name} already on Campus APs")

cisco = nb.dcim.manufacturers.get(name="Cisco")
ap_type = get_or_create(nb.dcim.device_types, "Device type C9120AXI-B", {"model": "C9120AXI-B", "manufacturer": cisco.id},
                        u_height=0, part_number="C9120AXI-B")
ap_role = get_or_create(nb.extras.roles, "Role Wireless AP", {"name": "Wireless AP"},
                        content_types=["dcim.device"], color="00bcd4", description="Wi-Fi access point")
for site in SITES:
    s = site.lower()
    ap = nb.dcim.devices.get(name=f"{s}-ap01")
    if ap is None:
        ap = nb.dcim.devices.create(name=f"{s}-ap01", device_type=ap_type.id, role=ap_role.id, status=active.id,
                                    location=locations[site].id, tenant=corp_it.id,
                                    controller_managed_device_group=group.id, serial=f"AP{SITES[site]}001")
        say("+", f"{s}-ap01 created")
    else:
        safe(ap.name, lambda a=ap: set_fields(a, f"{a.name} in Campus APs", controller_managed_device_group=group.id))
    ap_port = nb.dcim.interfaces.get(device=ap.name, name="GigabitEthernet0")
    if ap_port is None:
        ap_port = nb.dcim.interfaces.create(device=ap.id, name="GigabitEthernet0", type="1000base-t",
                                            status=active.id, description="Uplink to access switch")
        say("+", f"{ap.name} Gi0 created")
    sw_port = nb.dcim.interfaces.get(device=f"{s}-acc01", name="GigabitEthernet1/0/2")
    if sw_port:
        safe("AP cable", lambda a=ap_port, b=sw_port: cable(a, "dcim.interface", b, "dcim.interface", "cat6",
                                                              f"{s}-ap01 Gi0 <-> {s}-acc01 Gi1/0/2"))

print(f"\nDone: {counts['+']} changes, {counts['=']} already in place, {counts['!']} problems")
