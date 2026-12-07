"""First API test: read the SFO1 devices and update one description.
Run from the repo folder:  py test_nautobot.py   (or python3 on macOS/Linux)
"""
import pynautobot
from pathlib import Path

# Read the API token from the .env file in the same folder
env = {}
for line in Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip()

nb = pynautobot.api("http://localhost:8080", token=env["NAUTOBOT_SUPERUSER_API_TOKEN"])

# Read: every device at SFO1
print("Devices at SFO1:")
for device in nb.dcim.devices.filter(location="SFO1"):
    print(" ", device.name, device.serial)

# Write: update one device's description
core = nb.dcim.devices.get(name="sfo1-core01")
core.description = "Updated from Python"
core.save()
print("Updated description on", core.name)
