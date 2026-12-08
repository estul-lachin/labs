# phpunit-eval-stdin-rce

<!-- A documented project shown on uig.me/labs as "documented, not auto-checked" once DATE is set
     in project.conf. Screenshots are added via ./lab shot and linked with relative paths. -->

## Overview

During Experiment 4 of my Honeypot #2 (a non-executing HTTP port 80 decoy), my Wazuh rule `100233`
(level 12, HTTP RCE / command injection) fired on `2026-12-04 16:56:31 UTC` when `193[.]111[.]117[.]34`
sent a `POST` request to `/vendor/phpunit/phpunit/src/Util/PHP/eval-stdin.php` carrying a classic
stage-1 RCE verification probe (`<?php system('echo PAST752979; id'); ?>`).

Because the honeypot decoy never executes PHP and always returns `404`, I replayed the exact request
inside a fully isolated, offline Docker Compose network (`internal: true`) to:

1. Verify what actually makes an exposed `eval-stdin.php` exploitable (**`php://input` vs. `php://stdin`**).
2. Capture the control (`GET /`) vs. trigger (`POST .../eval-stdin.php`) traffic in Wireshark.
3. Validate my production Wazuh rule (`100233`) offline with `wazuh-logtest-legacy` and audit its
   exact regex for blind spots.

## What I built

| Component | Role |
|---|---|
| `replay-target` (`php:8.4-apache`, `cap_drop: ALL`) | Isolated Apache+PHP container on an `internal: true` bridge network, serving PHPUnit 5.6.2's `eval-stdin.php` under `/vendor/phpunit/phpunit/src/Util/PHP/` |
| `replay-attacker` (`alpine:3.21`, `cap_drop: ALL`) | Offline client container on the same `internal: true` network (verified DNS/egress failure before testing) |
| Ephemeral `tcpdump` sidecar + Wireshark | Attached to `replay-target`'s network namespace to capture HTTP port 80 traffic to `capture.pcap` |
| Local `wazuh/wazuh-manager:4.14.9` container | Offline `wazuh-logtest-legacy` harness loading `local_decoder.xml`, `local_rules.xml`, and `internal_options.conf` |

## What I did

**1. Vulnerable vs. patched behavior (`php://input` vs. `php://stdin`)**

My first build accidentally used PHPUnit `5.7.27`, which returned `200 OK` with `Content-Length: 0`
and executed nothing. Comparing the two versions made the root cause of CVE-2017-9841 immediately clear:

| PHPUnit version | `eval-stdin.php` implementation | Exploitable over HTTP POST? |
|---|---|---|
| `<= 4.8.27` / `<= 5.6.2` (vulnerable) | `eval('?>' . file_get_contents('php://input'));` | Yes — `php://input` reads the raw HTTP POST body |
| `>= 4.8.28` / `>= 5.6.3` (patched) | `eval('?>' . file_get_contents('php://stdin'));` | No — `php://stdin` is empty under `mod_php` / PHP-FPM |

After switching to PHPUnit `5.6.2`, replaying the honeypot's exact benign verification body
(`<?php system('echo PAST752979; id'); ?>`) executed immediately and returned the marker plus `id` output:

```text
HTTP/1.1 200 OK
Server: Apache/2.4.71 (Debian)
X-Powered-By: PHP/8.4.28

PAST752979
uid=0(root) gid=0(root) groups=0(root)
```

*Note on `uid=0(root)`*: Production Apache workers normally drop privileges to `www-data` (UID 33).
In this lab container, `cap_drop: ALL` blocked Apache's `setgid(33)` call
(`AH02156: setgid: unable to set group id to Group 33`), leaving the worker running as `uid=0`.

**2. Packet capture in Wireshark**

Running a control `GET /` (returning `403 Forbidden`) followed by the `POST` to `eval-stdin.php`
(returning `200 OK`) produced a clean side-by-side capture with the plaintext PHP body visible in the
`Line-based text data: text/plain` dissector:

![Wireshark capture showing GET / control (403) and POST /vendor/phpunit/phpunit/src/Util/PHP/eval-stdin.php (200 OK) with the PHP body expanded](screenshots/01-wireshark-phpunit-post.jpg)

![Wireshark capture of the HTTP 200 OK response returning the executed command output (PAST752979 and uid=0)](screenshots/02-wireshark-phpunit-response.jpg)

**3. Offline Wazuh rule validation (`100233` / level 12)**

Feeding the original honeypot `full_log` JSON through `wazuh-logtest-legacy` confirmed:
- Phase 2 decoded all fields cleanly via the built-in `json` decoder.
- Phase 3 fired rule **`100233` (level 12, `Honeypot2: HTTP RCE / command injection attempt`)**.

## What I learned

- **Fastest triage check for CVE-2017-9841 exposure:** If `/vendor/phpunit/.../eval-stdin.php` is
  reachable on a web server, inspect whether it reads `php://input` (vulnerable) or `php://stdin`
  (patched)—and block public access to `/vendor/` at the web server regardless.
- **Stage-1 probes are not the whole story:** A body containing only `echo <token>; id` is a
  scanner's confirmation check. In a real incident, always hunt for the follow-up request from the
  same source if the server returned `200 OK`.
- **Auditing the exact regex in `100233` uncovered two real blind spots:**
  Rule `100233` fired because the body contained `system(`, **not** because of the `eval-stdin.php`
  path. As a result:
  1. An empty-body recon probe (`GET /vendor/phpunit/.../eval-stdin.php`) falls through to base rule
     `100230` (level 3) and does not alert.
  2. A PHP short-tag payload (`<?= ... ?>`) that avoids `system`/`eval` bypasses both `100233` and
     `100236` (which matches `<?php` only).
- **Container hardening quirk (`cap_drop: ALL`):** Dropping `CAP_SETGID`/`CAP_SETUID` on an Apache
  image that starts as root prevents worker privilege drop—better to run rootless or keep only the
  capabilities needed for privilege separation.

## Related

- [uig.me/detections](https://uig.me/detections): Sigma/KQL detection rules
- [uig.me/writing/port-80-decoy-three-days](https://uig.me/writing/port-80-decoy-three-days/): Full Experiment 4 HTTP decoy research note
