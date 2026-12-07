# Nautobot Network Source-of-Truth Lab

A complete, working [Nautobot](https://docs.nautobot.com) 3.1 lab: the platform deployed on Docker Compose, a fully modeled three-site enterprise network loaded through bulk CSV imports, and Python automation that builds and links the rest of the data through Nautobot's REST API.

Built by **Vivek Mahajen** ([github.com/vivekmahajen-star](https://github.com/vivekmahajen-star)) as a hands-on network automation project.

| | |
|---|---|
| **Platform** | Nautobot 3.1 · PostgreSQL 17 · Redis 7 · Celery worker + beat |
| **Network modeled** | 2 regions · 3 sites · 12 devices · 36 interfaces · 21 cables |
| **Also modeled** | Racks and power · circuits · IPAM and VRFs · VLANs · hub-and-spoke IPsec VPN · VMware cluster with 4 VMs · Wi-Fi controller, APs and SSIDs · tenancy |
| **Automation** | 5 idempotent Python scripts using `pynautobot` |
| **Runs on** | Windows (Docker Desktop + WSL 2), macOS or Linux |

---

## Contents

- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Loading the lab data](#loading-the-lab-data)
- [Automation scripts](#automation-scripts)
- [The lab network](#the-lab-network)
- [Data model](#data-model)
- [Problems solved along the way](#problems-solved-along-the-way)
- [Day-to-day commands](#day-to-day-commands)
- [Security notes](#security-notes)
- [Production next steps](#production-next-steps)
- [Repository layout](#repository-layout)

---

## Architecture

Five containers work as one application. The web container serves the UI and API; long-running work such as CSV imports goes onto a Redis queue and runs on the Celery worker; everything is stored in PostgreSQL.

```mermaid
flowchart LR
    browser["Browser<br/>web UI"] --> web
    tools["Python · Ansible · CI<br/>REST + GraphQL API"] --> web
    subgraph compose["docker compose"]
        init["media_permissions<br/>one-off init"] -.-> web
        web["nautobot<br/>UI + API :8080"]
        worker["celery_worker<br/>runs Jobs"]
        beat["celery_beat<br/>scheduled Jobs"]
        redis[("redis<br/>queue + cache")]
        pg[("postgres<br/>all data")]
        web -- queues jobs --> redis
        worker <--> redis
        beat --> redis
        web --> pg
        worker --> pg
    end
```

**Startup ordering** is enforced with health checks:

1. `postgres` and `redis` start and report healthy.
2. `media_permissions` hands the media volume to the unprivileged `nautobot` user, then exits.
3. `nautobot` runs database migrations, creates the admin user from `.env`, then reports healthy.
4. `celery_worker` and `celery_beat` start only after Nautobot is healthy.

---

## Quick start

**Prerequisites:** Docker Desktop (on Windows, with WSL 2) and, for the scripts, Python 3.10 or newer.

### Windows (PowerShell)

```powershell
git clone https://github.com/vivekmahajen-star/nautobot-docker.git
cd nautobot-docker
powershell -ExecutionPolicy Bypass -File scripts\gen-secrets.ps1   # creates .env, prints the admin login
docker compose up -d
docker compose ps        # wait until nautobot shows (healthy): about 3–5 minutes on first start
```

### macOS / Linux

```bash
git clone https://github.com/vivekmahajen-star/nautobot-docker.git
cd nautobot-docker
make init      # creates .env with random secrets and prints the admin login
make up
make ps        # wait until nautobot shows (healthy)
```

Then open **http://localhost:8080** and log in as `admin` with the password the script printed (also in `.env` as `NAUTOBOT_SUPERUSER_PASSWORD`).

### Python setup for the scripts

```bash
pip install -r requirements.txt        # Windows: py -m pip install -r requirements.txt
python test_nautobot.py                # Windows: py test_nautobot.py
```

Every script reads the API token from `.env` in the same folder, so there is nothing to paste.

> **Windows tip:** if `py` is not recognized right after installing Python, open a new terminal, or run
> `Set-Alias py "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"` in the current one.

---

## Loading the lab data

The data goes in three rounds. Order matters: every object refers to objects that must already exist (see [Data model](#data-model)).

### How to import a CSV

In Nautobot, open the object's list page, choose **Actions → Import from file**, upload the CSV, click **Run Job Now**, and wait for **Completed**. Pages without an Import action (such as VM interfaces) can use the system job directly: **Jobs → Import Objects**, then pick the content type.

Imports run on the Celery worker as the built-in *Import Objects* job. Related objects are referenced by **natural key**, for example `device_type__manufacturer__name` + `device_type__model`, and `NoObject` means "none".

### Round 1: the core network (`data/round1/`)

| # | File | Page (`http://localhost:8080/...`) |
|---|---|---|
| 1 | `01_location_types.csv` | `dcim/location-types/` |
| 2 | `02_locations.csv` | `dcim/locations/` |
| 3 | `03_roles.csv` | `extras/roles/` |
| 4 | `04_manufacturers.csv` | `dcim/manufacturers/` |
| 5 | `05_platforms.csv` | `dcim/platforms/` |
| 6 | `06_device_types.csv` | `dcim/device-types/` |
| 7 | `07_devices.csv` | `dcim/devices/` |
| 8 | `08_interfaces.csv` | `dcim/interfaces/` |
| 9 | `09_prefixes.csv` | `ipam/prefixes/` |
| 10 | `10_vlans.csv` | `ipam/vlans/` |
| 11 | `11_ip_addresses.csv` | `ipam/ip-addresses/` |

Then run **`assign_mgmt_ips.py`** to attach each management IP to its interface and set it as the device's primary IPv4.

### Round 2: racks, circuits, VPN, virtualization, power, wireless (`data/round2/`)

First run **`prep_site_types.py`**: it lets Site locations hold racks, power panels, clusters and circuit terminations.

| # | File | Page | # | File | Page |
|---|---|---|---|---|---|
| 12 | `12_tenant_groups.csv` | `tenancy/tenant-groups/` | 25 | `25_vpn_tunnels.csv` | `vpn/vpn-tunnels/` |
| 13 | `13_tenants.csv` | `tenancy/tenants/` | 26 | `26_cluster_types.csv` | `virtualization/cluster-types/` |
| 14 | `14_more_roles.csv` | `extras/roles/` | 27 | `27_clusters.csv` | `virtualization/clusters/` |
| 15 | `15_rack_groups.csv` | `dcim/rack-groups/` | 28 | `28_virtual_machines.csv` | `virtualization/virtual-machines/` |
| 16 | `16_racks.csv` | `dcim/racks/` | 29 | `29_vm_interfaces.csv` | Jobs → Import Objects |
| 17 | `17_providers.csv` | `circuits/providers/` | 30 | `30_power_panels.csv` | `dcim/power-panels/` |
| 18 | `18_circuit_types.csv` | `circuits/circuit-types/` | 31 | `31_power_feeds.csv` | `dcim/power-feeds/` |
| 19 | `19_circuits.csv` | `circuits/circuits/` | 32 | `32_rirs.csv` | `ipam/rirs/` |
| 20 | `20_circuit_terminations.csv` | `circuits/circuit-terminations/` | 33 | `33_vrfs.csv` | `ipam/vrfs/` |
| 21 | `21_vpn_phase1_policies.csv` | `vpn/vpn-phase-1-policies/` | 34 | `34_supported_data_rates.csv` | `wireless/supported-data-rates/` |
| 22 | `22_vpn_phase2_policies.csv` | `vpn/vpn-phase-2-policies/` | 35 | `35_radio_profiles.csv` | `wireless/radio-profiles/` |
| 23 | `23_vpn_profiles.csv` | `vpn/vpn-profiles/` | 36 | `36_wireless_networks.csv` | `wireless/wireless-networks/` |
| 24 | `24_vpns.csv` | `vpn/vpns/` | | | |

Then run **`connect_lab.py`**, and add the two VPN policies to the profile in the web UI (see [problem 5](#5-a-bug-in-nautobots-own-api)).

### Round 3: link everything

Run **`link_everything.py`**. Afterwards every object in the lab is connected to at least one other.

---

## Automation scripts

All scripts are **idempotent**: re-running them is safe. Output uses `+` for a change, `=` for already in place and `!` for a problem with Nautobot's reason. Failed steps are reported, never claimed as done.

| Script | When | What it does |
|---|---|---|
| `test_nautobot.py` | Any time | Reads the SFO1 devices and updates one description: a first read/write through the API. |
| `assign_mgmt_ips.py` | After round 1 | Attaches each device's management IP to its management interface (router Gi0/0/1, core Management1, access switch Vlan99, which it creates) and sets it as primary IPv4. |
| `prep_site_types.py` | Before round 2 | Adds content types to the Site location type so it can hold racks, rack groups, power panels, clusters and circuit terminations. |
| `connect_lab.py` | After round 2 | Mounts devices in racks (U40/38/36), cables router ↔ core ↔ access and the internet circuit into each router, checks the VPN profile's policies, and creates the hub-and-spoke VPN tunnel endpoints. |
| `link_everything.py` | Round 3 | Links prefixes to VLANs, sites, RIR, VRF and tenant; configures access and trunk ports; adds routers to VRFs; cables the MPLS circuits; adds core switch PSUs cabled to rack feeds A/B; builds the NYC1 server VLAN, subnet and VM IPs; and builds the wireless controller, one AP per site, SSIDs, radio profiles and data rates. |

A quick look at the API from GraphQL (open `http://localhost:8080/graphql/`):

```graphql
{
  devices {
    name
    location { name }
    role { name }
    platform { name network_driver }
    primary_ip4 { address }
    interfaces { name type mgmt_only }
  }
}
```

---

## The lab network

All data is fictional lab data.

```mermaid
flowchart TB
    inet(("Internet<br/>Acme Fiber"))
    mpls(("MPLS WAN<br/>MetroNet"))
    subgraph west["Region: West"]
        subgraph sfo["SFO1"]
            sr["sfo1-rtr01"] --- sc["sfo1-core01"] --- sa["sfo1-acc01"] --- sap["sfo1-ap01"]
        end
        subgraph lax["LAX1"]
            lr["lax1-rtr01"] --- lc["lax1-core01"] --- la["lax1-acc01"] --- lap["lax1-ap01"]
        end
    end
    subgraph east["Region: East · VPN hub"]
        subgraph nyc["NYC1"]
            nr["nyc1-rtr01"] --- nc["nyc1-core01"] --- na["nyc1-acc01"] --- nap["nyc1-ap01"]
            vms["NYC1-VSPHERE-01<br/>dns01 · dhcp01 · nms01 · git01"]
            wlc["NYC1-WLC01<br/>wireless controller"]
        end
    end
    inet --- sr & lr & nr
    mpls --- sr & lr & nr
    sr -. "IPsec SFO1-to-NYC1" .-> nr
    lr -. "IPsec LAX1-to-NYC1" .-> nr
```

### Per site (same pattern at SFO1, LAX1, NYC1)

| Layer | What is modeled |
|---|---|
| Circuits | Internet (Acme Fiber, 1 Gbps) cabled to router Gi0/0/0 · MPLS (MetroNet, 500 Mbps) cabled to router Gi0/0/2 |
| Rack | 42U rack in the site's server room · router U40, core U38, access U36 |
| Power | UPS power panel · feeds A and B cabled to the core switch's PSU1 and PSU2 |
| Devices | Cisco ISR4331 router · Arista DCS-7050SX3 core switch · Cisco C9300-48P access switch · Cisco C9120AXI access point |
| Cabling | Router Gi0/0/1 ↔ core Ethernet1 (cat6) · core Ethernet2 ↔ access Te1/1/1 (OM4 trunk, VLANs 10/20/99) · access Gi1/0/2 ↔ AP (cat6) |
| VLANs / subnets | VLAN 10 Users `10.<n>.10.0/24` · VLAN 20 Voice `10.<n>.20.0/24` · VLAN 99 Management `10.<n>.255.0/24` |
| Management IPs | Router `.1`, core `.2`, access `.3` on the management /24 |

Site numbers: SFO1 = 1, LAX1 = 2, NYC1 = 3.

### Shared services

| Area | What is modeled |
|---|---|
| IPAM | `10.0.0.0/8` (RIR RFC 1918) → one `/16` per site → `/24` per VLAN · all site subnets in VRF CORP · routers in VRFs CORP and GUEST |
| VPN | VPN *Corp-WAN* (IPsec, hub and spoke) · profile *Site-to-Site IPsec* with IKEv2 AES-256/SHA-256 (DH 14) and ESP AES-256/SHA-256 · tunnels SFO1→NYC1 and LAX1→NYC1, each spoke protecting its site `/16` |
| Virtualization | VMware vSphere cluster at NYC1 · 4 VMs on VLAN 30 Servers, `10.3.30.11`–`.14` |
| Wireless | Controller NYC1-WLC01 managing device group *Campus APs* (3 APs) · SSIDs Corp-WiFi (WPA2 Enterprise) and Guest-WiFi · 5 GHz and 2.4 GHz radio profiles with 802.11ac/ax/n data rates |
| Tenancy | Tenant group *Business Units* · tenants Corporate IT, Engineering, Sales · all network devices and prefixes belong to Corporate IT |

---

## Data model

Each arrow points at something that must exist first, which is why the imports run in order. Dashed arrows are links made by the Python scripts.

```mermaid
flowchart BT
    subgraph org["Organization"]
        LT["Location Type"]; L["Location"]; R["Role"]; T["Tenant"]; TG["Tenant Group"]
    end
    subgraph dcim["Devices and racks"]
        MF["Manufacturer"]; PL["Platform"]; DT["Device Type"]; RG["Rack Group"]; RK["Rack"]
        D["Device"]; IF["Interface"]; CB["Cable"]; PP["Power Panel"]; PF["Power Feed"]; PO["Power Port"]
    end
    subgraph ipam["IPAM"]
        RIR["RIR"]; VRF["VRF"]; PX["Prefix"]; IP["IP Address"]; VL["VLAN"]
    end
    subgraph circ["Circuits"]
        PV["Provider"]; CT["Circuit Type"]; C["Circuit"]; TM["Circuit Termination"]
    end
    subgraph vpn["VPN"]
        P1["Phase 1 Policy"]; P2["Phase 2 Policy"]; VP["VPN Profile"]; V["VPN"]; TU["VPN Tunnel"]; EP["Tunnel Endpoint"]
    end
    subgraph virt["Virtualization"]
        CLT["Cluster Type"]; CL["Cluster"]; VM["Virtual Machine"]; VI["VM Interface"]
    end
    subgraph wifi["Wireless"]
        WC["Controller"]; DG["Device Group"]; WN["Wireless Network"]; RP["Radio Profile"]; DR["Data Rate"]
    end
    L --> LT; T --> TG
    PL --> MF; DT --> MF; RG --> L; RK --> RG; RK --> L; RK --> R; RK --> T
    D --> DT; D --> PL; D --> R; D --> L; D -.-> RK; D -.-> T; D -.-> VRF; D -.-> DG; D -.-> IP
    IF --> D; IF -.-> VL; PO -.-> D
    CB -.-> IF; CB -.-> TM; CB -.-> PO; CB -.-> PF
    PP --> L; PP --> RG; PF --> PP; PF --> RK
    VRF --> T; IP --> PX; IP -.-> IF; IP -.-> VI; VL --> L
    PX -.-> VL; PX -.-> L; PX -.-> RIR; PX -.-> VRF; PX -.-> T
    C --> PV; C --> CT; C --> T; TM --> C; TM --> L
    VP -.-> P1; VP -.-> P2; V --> VP; V --> R; V --> T; TU --> V; TU --> VP; TU -.-> EP
    EP -.-> D; EP -.-> PX; EP -.-> R
    CL --> CLT; CL --> L; CL --> T; VM --> CL; VM --> R; VM --> T; VM -.-> IP; VI --> VM
    WN --> T; WC -.-> L; DG -.-> WC; DG -.-> WN; DG -.-> RP; RP -.-> DR
```

Built into a new Nautobot: the **Active** and **Connected** statuses, the **Global** IP namespace, and the **Hub**/**Spoke** roles.

---

## Problems solved along the way

Real issues hit while building this lab, how each was diagnosed, and the fix.

### 1. Nautobot crash-looped on first start
**Symptom:** `nautobot` never became healthy; the logs repeated `PermissionError: [Errno 13] Permission denied: '/opt/nautobot/media/devicetype-images'`.
**Cause:** Docker created the named media volume owned by `root`, but Nautobot runs as the unprivileged `nautobot` user.
**Fix:** a one-time `chown` of the volume, then a `media_permissions` init container so fresh deployments fix it automatically before Nautobot starts.

### 2. The script couldn't find any IP addresses
**Symptom:** `assign_mgmt_ips.py` reported all 9 management IPs as "not found".
**Cause:** Nautobot stores an IP as two fields, host and mask length. Searching `10.1.255.1/32` matches host **and** mask exactly, but the IPs were stored as `/24`.
**Fix:** search by the bare address (`10.1.255.1`), which matches the host under any mask. Diagnosed by reading the filter's implementation rather than assuming the data was missing.

### 3. Every cable was rejected
**Symptom:** `Related object not found using the provided attributes: {'pk': …}` on the `status` field for all 21 cables.
**Cause:** statuses in Nautobot are scoped per object type. *Active* is valid for devices and IPs, but cables only accept *Connected*, *Planned* or *Decommissioning*, so Active was "not found" among cable statuses.
**Fix:** cables now use the *Connected* status.

### 4. Many-to-many fields look empty through the API
**Symptom:** on re-runs, trunk VLANs and radio-profile data rates were saved again even though they were already set.
**Cause:** Nautobot leaves many-to-many fields out of standard API responses by default, so the script saw them as empty.
**Impact:** harmless (the same values are written again). The fix is to request those fields explicitly when comparing.

### 5. A bug in Nautobot's own API
**Symptom:** linking the VPN profile to its phase 1/phase 2 policies failed with `VPNProfilePhase1PolicyAssignment() got unexpected keyword arguments: '_custom_field_data'` (Nautobot 3.1.8).
**Cause:** a server-side bug when creating that link through the REST API.
**Fix:** link the policies in the web UI (**VPN → VPN Profiles → Site-to-Site IPsec → Edit**, weight 100). `connect_lab.py` now checks the link and prints these instructions instead of claiming success.

### Setup notes for Windows
- `docker` not recognized after installing Docker Desktop: open a new terminal.
- `failed to connect to the docker API … docker_engine`: Docker Desktop isn't running; wait for **Engine running**.
- `WSL not installed`: run `wsl --install --no-distribution` in an admin terminal, then restart.
- Re-importing a CSV gives "already exists" errors: harmless, the uniqueness check is working.

---

## Day-to-day commands

| Task | Windows | macOS / Linux |
|---|---|---|
| Start | `docker compose up -d` | `make up` |
| Stop (keeps data) | `docker compose down` | `make down` |
| Status / health | `docker compose ps` | `make ps` |
| Follow logs | `docker compose logs -f nautobot` | `make logs` |
| Nautobot Python shell | `docker compose exec nautobot nautobot-server nbshell` | `make shell` |
| Back up the database | — | `make backup` |
| **Delete all data** | `docker compose down -v` | `make destroy` |

Docker Desktop must be running first. After a reboot, open it, then start the stack.

---

## Security notes

- **`.env` is never committed** (it is in `.gitignore`). It holds the secret key, database and Redis passwords, and the admin password and API token. Share `.env.example` instead and generate fresh secrets with the gen-secrets script.
- Change the admin password after first login (**admin → Profile**).
- PostgreSQL and Redis are not published outside the Docker network; only port 8080 is.

## Production next steps

- TLS through a reverse proxy (nginx, Traefik or Caddy) and a real hostname in `NAUTOBOT_ALLOWED_HOSTS`.
- Secrets from a vault rather than a file; scheduled database backups.
- Monitoring of the Celery queue and more workers as Job volume grows (`docker compose up -d --scale celery_worker=3`).
- Drive device configuration from this data: Golden Config app, Ansible inventory via the `networktocode.nautobot` collection, and CI checks with custom Nautobot Jobs.

---

## Repository layout

```
nautobot-docker/
├── docker-compose.yml        # postgres, redis, media_permissions, nautobot, celery_worker, celery_beat
├── .env.example              # template; real .env is generated and git-ignored
├── Makefile                  # make init / up / down / logs / backup … (macOS, Linux)
├── requirements.txt          # pynautobot
├── scripts/
│   ├── gen-secrets.sh        # fills .env with random secrets (bash)
│   └── gen-secrets.ps1       # same, for Windows PowerShell
├── config/                   # optional custom nautobot_config.py
├── data/
│   ├── round1/               # 01–11: locations, roles, devices, interfaces, IPAM
│   └── round2/               # 12–36: tenancy, racks, circuits, VPN, virtualization, power, wireless
├── test_nautobot.py          # first API read/write
├── assign_mgmt_ips.py        # after round 1
├── prep_site_types.py        # before round 2
├── connect_lab.py            # after round 2
└── link_everything.py        # round 3
```

The scripts stay in the repo root because they read `.env` from their own folder.
