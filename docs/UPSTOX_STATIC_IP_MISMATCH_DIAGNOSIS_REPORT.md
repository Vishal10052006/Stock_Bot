# STOCK_BOT — Upstox Static IP Mismatch & Network Egress Diagnostic Report

**Audit Timestamp:** 2026-11-01T15:42:00+05:30  
**Authority:** `OBSERVATION_ONLY`  
**Execution Safety Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Locked — 0 live orders)  
**Risk Sizing Configuration:** `RiskConfig(allow_resize=False)` (Frozen)  
**Partition Sealed State:** `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`  
**Investigation Mode:** Read-Only Network Diagnostics (Zero configuration changes)

---

## 1. Executive Summary & Root Cause Findings

The account owner confirmed that the Upstox Developer Console was configured on **2026-10-31** with:
- **Registered Primary IPv6:** `2405:201:4016:2da3:378b:1398:991e:99de`
- **Registered Secondary IPv4:** `49.36.185.233`

However, read-only preflight probes to the Upstox account-level API (`/v3/user/get-funds-and-margin`) continue to fail with **HTTP 401 `UDAPI1221`** ("The API you are trying to access is permitted only when requested from the static IP configured in your account.").

Our independent low-level network socket and routing diagnostics have identified the exact root cause:

| Dimension | Registered in Upstox (2026-10-31) | Actual Host Egress (2026-11-01) | Match Status | Underlying Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| **Primary IPv6** | `2405:201:4016:2da3:378b:1398:991e:99de` | `2405:201:4016:2da3:512:757e:e5a0:1f24` | ❌ **MISMATCH** | **RFC 4941 / RFC 8981 IPv6 Privacy Extensions:** The `/64` prefix matches, but Linux generates rotating temporary dynamic interface IDs. |
| **Secondary IPv4** | `49.36.185.233` | `49.36.185.1` | ❌ **MISMATCH** | **ISP Carrier-Grade NAT (CGNAT) Pooling:** Reliance Jio dynamic public IPv4 pool rotated from `.233` to `.1`. |
| **Active Protocol** | Dual-stack configured | **IPv6 selected by default** | ⚠️ **IPv6 PREFERRED** | Cloudflare publishes both A and AAAA records for `api.upstox.com`; Linux RFC 6724 rules connect via IPv6 by default. |

---

## 2. Comprehensive Network Discovery & Socket Diagnostics

### 2.1 Public IP Discovery via Trusted Services

Using external HTTPS discovery services from the host machine outside sandbox isolation:

- **Public IPv4 Egress (`curl -4 -s https://ifconfig.me`):**  
  `49.36.185.1`
- **Public IPv6 Egress (`curl -6 -s https://ifconfig.me`):**  
  `2405:201:4016:2da3:512:757e:e5a0:1f24`

### 2.2 DNS Resolution for `api.upstox.com`

Upstox API domains are fronted by Cloudflare with dual-stack DNS resolution:

```text
Host: api.upstox.com (Port 443)
  - IPv6 (AAAA): 2606:4700:4407::6812:284d
  - IPv6 (AAAA): 2a06:98c1:310c::ac40:93b3
  - IPv4 (A):    172.64.147.179
  - IPv4 (A):    104.18.40.77
```

### 2.3 Outbound Socket Binding to `api.upstox.com`

When the application process initiates a TLS connection to `api.upstox.com:443`, the operating system socket layer binds to:

```text
Protocol: IPv6 (AF_INET6, SOCK_STREAM)
Local Socket IP (Egress to Upstox): 2405:201:4016:2da3:512:757e:e5a0:1f24
Remote Peer IP (Cloudflare Edge):   2606:4700:4407::6812:284d
```

> [!IMPORTANT]
> Because `api.upstox.com` resolves with IPv6 AAAA records, Linux standard RFC 6724 address selection connects via **IPv6**. Upstox's edge servers receive requests with source IP `2405:201:4016:2da3:512:757e:e5a0:1f24`. Because this does not match the registered static IP `2405:201:4016:2da3:378b:1398:991e:99de`, Upstox rejects the request with `UDAPI1221`.

---

## 3. Host Interface, Routing, & Privacy Extensions Inspection

### 3.1 Local Interface Inspection (`ip -6 addr` & `ip -4 addr`)

```text
Interface wlo1 (Wi-Fi, Reliance Jio Gateway):
  - IPv4: 192.168.29.139/24 (Private NAT) -> Gateway: 192.168.29.1
  - IPv6 Temporary (RFC 4941): 2405:201:4016:2da3:512:757e:e5a0:1f24/64 (temporary dynamic, valid_lft 3601s)
  - IPv6 Permanent (SLAAC):   2405:201:4016:2da3:7679:30c7:65e1:9594/64 (mngtmpaddr noprefixroute)
```

### 3.2 Linux Kernel IPv6 Privacy Configuration (`sysctl`)

```text
net.ipv6.conf.all.use_tempaddr = 2
net.ipv6.conf.default.use_tempaddr = 2
net.ipv6.conf.wlo1.use_tempaddr = 2
```

**Technical Explanation:**
- `use_tempaddr = 2` instructs the Linux kernel to generate randomized temporary addresses for outbound connections and regenerate them periodically (typical lifetime: 3600 seconds / 1 hour).
- The address registered on 2026-10-31 (`...378b:1398:991e:99de`) was a temporary dynamic address that was subsequently rotated by the kernel, or originated from a secondary device (e.g., smartphone or browser on another workstation) on the same `/64` local network.
- As a result, the source address used for outbound connections changes across sessions.

### 3.3 Routing, VPN, and Proxy Verification

- **VPN Active:** None (No `tun`, `tap`, or `wg` interfaces detected).
- **Proxy Environment:** None (`http_proxy`, `https_proxy`, `all_proxy` are unset).
- **Routing Table:**
  - Default IPv4 route: `192.168.29.1 dev wlo1 proto dhcp`
  - Default IPv6 route: `fe80::f6ca:e7ff:fef9:1ee2 dev wlo1 proto ra metric 600`
  - Upstream ISP: Reliance Jio Infocomm Ltd (AS55836).

---

## 4. Account-Level API Probe Verification

A non-mutating, read-only HTTP request was made to `/v3/user/get-funds-and-margin` over both IPv6 and forced IPv4 to inspect Upstox's server-side response:

### Probe 1: Default Dual-Stack Connection (IPv6 Egress `2405:201:4016:2da3:512:757e:e5a0:1f24`)
- **HTTP Status:** `401 Unauthorized`
- **Error Code:** `UDAPI1221`
- **Message:** `"The API you are trying to access is permitted only when requested from the static IP configured in your account."`
- **Token Handling:** Authorization token redacted; zero credentials logged.

### Probe 2: Forced IPv4 Connection (IPv4 Egress `49.36.185.1`)
- **HTTP Status:** `401 Unauthorized`
- **Error Code:** `UDAPI1221`
- **Message:** `"The API you are trying to access is permitted only when requested from the static IP configured in your account."`
- **Reason:** Even when forcing IPv4, the current public CGNAT IP (`49.36.185.1`) does not match the registered secondary IPv4 (`49.36.185.233`).

---

## 5. Controlled Observation & Operational Containment Status

In accordance with our trading governance and the [Controlled Observation Qualification Protocol](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CONTROLLED_OBSERVATION_QUALIFICATION_PROTOCOL.md):

1. **Broker Isolation Invariant:**
   `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains strictly active. Zero live broker dispatches occurred.
2. **Readiness Evaluation:**
   Preflight reports `READY_STANDBY (OBSERVATION / MARKET CLOSED)` with a warning on live risk-context.
   Because the system is configured for paper observation, it safely falls back to local portfolio risk simulation.
3. **Streak Accountability:**
   Because live risk-context validation remains blocked by the static IP mismatch, genuine live execution qualification remains **`BLOCKED`**, preserving the current streak of **`0`**.

---

## 6. Actionable Operator Recommendations (Manual Configuration)

To permanently resolve the `UDAPI1221` restriction without recurring mismatches:

### Solution A: Update Upstox Developer Console with Current Egress (Short-Term)
Sign in to the [Upstox Developer Console](https://account.upstox.com/developer/apps) and update the app's IP allowlist with the currently active public IPs:
- **Primary IPv6:** `2405:201:4016:2da3:512:757e:e5a0:1f24`
- **Secondary IPv4:** `49.36.185.1`

> [!WARNING]
> On residential broadband (JioFiber / Airtel), both IPv4 (CGNAT) and IPv6 (temporary dynamic SLAAC) rotate periodically when the router reconnects or when temporary IPv6 lifetimes expire.

### Solution B: Fix Stable Egress Identity (Long-Term Architecture)
1. **Disable IPv6 Temporary Privacy Addresses for the Trading Interface:**
   If the user wishes to use the stable hardware-derived SLAAC IPv6 address (`2405:201:4016:2da3:7679:30c7:65e1:9594`), privacy extensions can be disabled on interface `wlo1` via `sysctl net.ipv6.conf.wlo1.use_tempaddr=0` or via NetworkManager connection settings (`ipv6.ip6-privacy = 0`). This ensures the interface identifier does not change across sessions.
2. **Dedicated Static IP / VPS Egress:**
   For sustained automated trading operations, route API traffic through a machine or proxy with a genuine static public IP address (such as an AWS/GCP/DigitalOcean droplet or a broadband connection with an ISP-allocated static IPv4).
