"""
Assign each lab device's management IP to its management interface
and set it as the device's primary IPv4 address.

  Router         -> GigabitEthernet0/0/1   (LAN side, faces the core)
  Core switch    -> Management1            (out-of-band management port)
  Access switch  -> Vlan99                 (management SVI, created if missing)

Safe to run more than once: anything already done is skipped.
Run from the nautobot-docker folder:  py assign_mgmt_ips.py
"""
from pathlib import Path

import pynautobot

NAUTOBOT_URL = "http://localhost:8080"

# Which interface carries the management IP, by device-name suffix
MGMT_INTERFACE = {
    "rtr01": "GigabitEthernet0/0/1",
    "core01": "Management1",
    "acc01": "Vlan99",
}
# Last octet of the management IP, by device-name suffix (10.<site>.255.<octet>)
MGMT_OCTET = {"rtr01": 1, "core01": 2, "acc01": 3}
# Second octet of the management IP, by site (matches the test data)
SITE_NUMBER = {"sfo1": 1, "lax1": 2, "nyc1": 3}


def read_token():
    """Read the API token from the .env file next to this script."""
    env = {}
    for line in Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env["NAUTOBOT_SUPERUSER_API_TOKEN"]


def main():
    nb = pynautobot.api(NAUTOBOT_URL, token=read_token())
    active = nb.extras.statuses.get(name="Active")

    done, skipped, failed = 0, 0, 0
    for device in nb.dcim.devices.all():
        try:
            site, suffix = device.name.split("-", 1)
            if site not in SITE_NUMBER or suffix not in MGMT_INTERFACE:
                print(f"- {device.name}: not part of the lab pattern, skipped")
                skipped += 1
                continue

            host = f"10.{SITE_NUMBER[site]}.255.{MGMT_OCTET[suffix]}"
            iface_name = MGMT_INTERFACE[suffix]

            # 1. Find the management IP (a bare address matches it whatever its mask)
            ip = nb.ipam.ip_addresses.get(address=host)
            if ip is None:
                print(f"! {device.name}: IP {host} not found in Nautobot, skipped")
                failed += 1
                continue

            # 2. Find the management interface, creating the SVI if needed
            iface = nb.dcim.interfaces.get(device=device.name, name=iface_name)
            if iface is None:
                iface = nb.dcim.interfaces.create(
                    device=device.id,
                    name=iface_name,
                    type="virtual",
                    status=active.id,
                    description="Management SVI (created by assign_mgmt_ips.py)",
                )
                print(f"  {device.name}: created interface {iface_name}")

            # 3. Attach the IP to the interface (skip if already attached)
            existing = nb.ipam.ip_address_to_interface.filter(interface=iface.id, ip_address=ip.id)
            if not list(existing):
                nb.ipam.ip_address_to_interface.create(ip_address=ip.id, interface=iface.id)

            # 4. Make it the device's primary IPv4 (skip if already set)
            current = device.primary_ip4.id if device.primary_ip4 else None
            if current == ip.id:
                print(f"= {device.name}: already {host} on {iface_name}")
                skipped += 1
                continue
            device.primary_ip4 = ip.id
            device.save()
            print(f"+ {device.name}: {host} -> {iface_name}, set as primary IPv4")
            done += 1

        except pynautobot.RequestError as err:
            print(f"! {device.name}: Nautobot refused the change: {err.error}")
            failed += 1

    print(f"\nDone: {done} updated, {skipped} skipped, {failed} failed")


if __name__ == "__main__":
    main()
