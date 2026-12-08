# docker-2375-escape-replay

<!-- A documented project shown on uig.me/labs as "documented, not auto-checked" once DATE is set
     in project.conf. Screenshots are added via ./lab shot and linked with relative paths. -->

## Overview

During Experiment 5 of my Honeypot #2 (a non-executing decoy listening on TCP 2375 for unauthenticated
Docker Remote API probes), my Wazuh rule `100245` (level 12) fired three times on automated container
creation and execution attempts from `54[.]86[.]87[.]30`.

Because the honeypot decoy never executes attacker payloads or pulls real images, I wanted to verify
the full attack chain and my detection logic end to end in a safe, isolated environment:

1. Replay the observed API sequence against a real `dockerd` bound **only to `127.0.0.1:2375`** on a
   disposable Ubuntu 24.04 VM (zero public exposure on port 2375; destroyed immediately after capture).
2. Replace the remote shell download with a harmless canary write to confirm host-filesystem impact
   without any outbound network call.
3. Capture the full loopback traffic in Wireshark and feed the control + escape event stream through
   `wazuh-logtest` against my production rules (`100240`–`100245`).

## What I built

| Component | Role |
|---|---|
| Disposable Ubuntu 24.04 VM (`dockerd` on `127.0.0.1:2375` only) | Isolated target; verified via `ss -ltnp` before running any test, destroyed immediately after |
| `tcpdump -i lo` + Wireshark | Full packet capture of benign vs. escape `POST /containers/create` requests |
| Local `wazuh/wazuh-manager:4.14.9` container | Offline `wazuh-logtest` harness loading `local_decoder.xml` and `local_rules.xml` (`100240`–`100245`) |

## What I did

**1. Observed honeypot sequence (MITRE ATT&CK T1613 → T1610 → T1611 → T1609)**

The automated scanner (`python-requests/2.25.1`) ran a three-step API sequence against port 2375:

```text
GET  /images/json                       # Check whether alpine:latest is present
POST /containers/create?name=a4-20071   # Request a privileged container with /:/host and host network
POST /containers/{id}/start             # Start container to execute payload
```

The create request combined three host-escape flags in `HostConfig`:
- `"Privileged": true`
- `"Binds": ["/:/host"]`
- `"NetworkMode": "host"`

**2. Safe replay with control groups (no outbound payload)**

Instead of running the attacker's remote download command, I substituted a harmless canary command
that writes a timestamp, UID, and hostname to `/host/tmp/replay-canary.txt`, then ran three groups
in sequence while capturing loopback traffic:

- **Control A (Recon only)**: `GET /version` and `GET /images/json`.
- **Control B (Benign container)**: `POST /containers/create?name=a4-20071-benign` without privileged
  flags or host binds, followed by `/start`.
- **Escape group**: `POST /containers/create?name=a4-20071` with `Privileged: true`, `Binds: ["/:/host"]`,
  and `NetworkMode: "host"`, followed by `/start`.

On the host VM, `/tmp/replay-canary.txt` appeared immediately from inside the container:

```text
replay-canary ts=2026-12-08T16:50:39Z uid=0 hostname=<lab-host>
<lab-host>
```

Notice that `hostname` matched the host VM rather than a random 12-character container ID—confirming
both the root filesystem bind (`/:/host`) and shared host network namespace (`NetworkMode: host`).

![Wireshark capture of POST /containers/create showing control vs. escape requests and the expanded JSON HostConfig Binds /:/host](screenshots/01-wireshark-create-escape.jpg)

**3. Wazuh rule validation (`wazuh-logtest`, 8/8 hits)**

I fed all 8 recorded events (in decoy JSON schema) through `wazuh-logtest` with my Honeypot #2
decoders and rules (`100240`–`100245`):

| # | Event | Winning Rule | Level | Expected |
|---|---|---|---|---|
| 1 | `GET /version` (Control A) | `100241` | 7 | Pass — enumeration |
| 2 | `GET /images/json` (Control A) | `100241` | 7 | Pass — enumeration |
| 3 | `GET /images/json` (Control B) | `100241` | 7 | Pass — enumeration |
| 4 | `POST /containers/create` (Control B, benign) | `100243` | 12 | Pass — stayed at L12 (no false escalation to `100244`) |
| 5 | `POST /containers/{id}/start` (Control B) | `100245` | 12 | Pass — container execution |
| 6 | `GET /images/json` (Escape group) | `100241` | 7 | Pass — enumeration |
| 7 | `POST /containers/create` (Escape group) | `100244` | 13 | Pass — escalated to host-escape rule |
| 8 | `POST /containers/{id}/start` (Escape group) | `100245` | 12 | Pass — container execution |

## What I learned

- **Never expose a real Docker daemon on a public lab interface.** Even for a five-minute test,
  binding `dockerd` strictly to `127.0.0.1:2375` (verified with `ss -ltnp`) eliminates the risk of
  internet scanners hijacking the test host.
- **Always run a benign control alongside the attack case.** Testing `a4-20071-benign` proved that
  rule `100243` (level 12) and child rule `100244` (level 13) separate normal container creation from
  host-escape configurations cleanly.
- **Reviewing the exact regex uncovered two real detection blind spots in `100244`:**
  1. **`HostConfig.Mounts`**: Docker's API accepts `Mounts` (`"Type": "bind", "Source": "/"`) as an
     alternative to `Binds`. A container using `Mounts` without `Privileged: true` or `host` network
     mode would stay at `100243` instead of escalating to `100244`.
  2. **`CapAdd` without `Privileged`**: Adding dangerous Linux capabilities such as `SYS_ADMIN` can
     enable host escape without setting `"Privileged": true`.
- **Offline `wazuh-logtest` needs both decoders and rules.** Copying only `local_rules.xml` failed
  because earlier honeypot rules in the same file depend on `local_decoder.xml`.

## Related

- [uig.me/detections](https://uig.me/detections): Sigma/KQL detection rules
- [uig.me/writing](https://uig.me/writing): Honeypot #2 incident reports and research notes
