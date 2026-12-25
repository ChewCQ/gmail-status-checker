# Gmail Status Checker

A small, free Windows tool for checking whether old Gmail addresses still accept mail — **no login, no API key, no server required**. Each check connects to Google's public mail server (`gmail-smtp-in.l.google.com` on port 25) up to `RCPT TO` and disconnects cleanly (`DATA` is never sent, so no email is ever sent).

- Bilingual UI: **English** and **简体中文** with an instant toggle.
- Streaming results in real time, status filters, clipboard export, CSV export, and manual **Open sign-in** confirmation for normal vs. QR-scan accounts.
- Privacy-first: lines like `name@gmail.com----password` are parsed in your browser so passwords never leave your PC, and email addresses are never logged or saved to disk.

---

## Download & Run (Windows — No Python Install Needed)

1. Go to the **Releases** page on GitHub and download **`Gmail-Status-Checker.zip`**.
2. Right-click `Gmail-Status-Checker.zip` and choose **Extract All...**.
3. Double-click **`Start.bat`**. Your browser will open automatically at `http://127.0.0.1:5000` (if port 5000 is busy, it automatically tries `5001`–`5010`).
4. Close the black console window when you are done.

> **Windows SmartScreen notice:** Because this tool is not signed with a commercial publisher certificate, Windows may show a warning the first time you run `Start.bat`. Click **More info** -> **Run anyway** only if you downloaded it from a source you trust. **Do not turn off your antivirus.**

> **Network note (Port 25):** Some home ISPs, mobile hotspots, or VPNs block outbound port 25. If every Gmail address returns `Could not check` mentioning port 25, the page will show a banner explaining that your network blocks port 25 — try switching to a different network. If you use a VPN, turn it off and try again.

---

## Status Meanings

| Status | English | 中文 | Meaning |
|---|---|---|---|
| `active` | Normal, or QR scan only | 正常 / 可能需扫码 | Google's mail server replied `250`/`251` and accepts mail. SMTP gives the same `250` reply for a normal account and for one requiring a QR scan at sign-in — use **Open sign-in / 打开登录页** and the dropdown to record the confirmed result. |
| `disabled` | SMS code + QR, or banned | 需接码+扫码 / 封禁 | Google replied `550 5.2.1` indicating the account is inactive or disabled (`DisabledUser`). |
| `not_found` | Does not exist | 不存在 | Google replied `550 5.1.1` / `NoSuchUser` — no account exists for this address. |
| `full` | Exists, storage full | 存在，空间已满 | Google replied `4.2.2` or `5.2.2` — the account exists, but its storage is full. |
| `unknown` | Could not check | 无法判断 | Any other reply, temporary failure, rate limit (`5.2.1` "receiving mail too fast", `421`, `4.7.x`, `5.7.x`), or port 25 connection failure. |
| `invalid` | Not a Gmail address | 不是 Gmail 地址 | Does not match a valid `@gmail.com` or `@googlemail.com` address (never sent to Google). |

> Google may delete accounts unused for 2 years. Sign in to the ones you want to keep.

---

## Limits

All rate-limit counters are kept in memory only (resetting daily at 00:00 UTC), and the active limits are shown on the page:

- **Own PC mode (default when listening on `127.0.0.1` without public flags):**
  - **100 addresses per check** (`LOCAL_MAX_BATCH = 100`) and **500 addresses per day** (`LOCAL_MAX_PER_DAY = 500`).
  - Connections rotate cleanly every 8 addresses (`SESSION_SIZE = 8`) with a brief pause so Google does not drop the connection after 10 addresses. After checking more than 50 addresses, wait about 10 minutes before the next big check.
- **Public website mode (non-loopback host or `PUBLIC_MODE` / Turnstile / tunnel env vars set):**
  - **20 addresses per check** (`PUBLIC_MAX_BATCH = 20`), **50 addresses per visitor IP per day** (`PUBLIC_MAX_PER_IP_PER_DAY = 50`), and **1,000 addresses per day total** (`PUBLIC_MAX_TOTAL_PER_DAY = 1000`).
- **One check at a time** — concurrent requests return HTTP 429 (`Another check is running`).
- **Windows PC only** — browsers on phones cannot open raw TCP port 25, and the standalone zip bundles Windows 64-bit Python.

---

## Running from Source & Checking Your Environment

If you cloned this repository instead of downloading the release zip:

1. **Check your environment** (Python version, installed packages, local ports `5000`–`5010`, and outbound port 25 connectivity):
   - Double-click `check_env.bat`, or run:
     ```powershell
     python check_env.py
     ```
2. **Start locally** (creates `.venv`, installs `flask` and `waitress`, and opens the browser):
   - Double-click `start.bat`, or run:
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\python.exe -m pip install -r requirements.txt
     .\.venv\Scripts\python.exe app.py --open
     ```
3. **Run unit tests**:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   node --test tests\test_app_js.mjs
   ```
4. **Build the standalone release zip** (`dist\Gmail-Status-Checker.zip`):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\build_share.ps1
   ```

---

## Advanced: Public Hosting with Cloudflare Tunnel & Turnstile

If you want to host your own copy publicly from a Windows PC (with outbound port 25 open) using Cloudflare Tunnel and Cloudflare Turnstile:

1. Add a domain you own to Cloudflare DNS and install `cloudflared` on Windows (`winget install --id Cloudflare.cloudflared`).
2. Create a Named Tunnel pointing to `http://127.0.0.1:5000` (`cloudflared tunnel login`, `cloudflared tunnel create ...`, `cloudflared tunnel route dns ...`).
3. Add a Cloudflare **Transform Rule -> Modify Request Header** setting `X-Tunnel-Secret` to a random secret string, so `CF-Connecting-IP` is trusted only for requests arriving through the tunnel.
4. Create a **Managed** Turnstile widget in Cloudflare Dashboard for your hostname.
5. Copy `.env.example` to `.env` (never commit `.env`), set `PUBLIC_MODE=1`, `TRUST_CF_TUNNEL=1`, `TUNNEL_SHARED_SECRET`, `TURNSTILE_SITEKEY`, `TURNSTILE_SECRET`, and `TURNSTILE_HOSTNAMES`, then run `start.bat` alongside `cloudflared tunnel run`.
