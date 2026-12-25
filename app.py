import argparse
import hmac
import ipaddress
import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, render_template, request
from waitress import create_server

from checker import check_batch

LOCAL_MAX_BATCH = 100
LOCAL_MAX_PER_DAY = 500
PUBLIC_MAX_BATCH = 20
PUBLIC_MAX_PER_IP_PER_DAY = 50
PUBLIC_MAX_TOTAL_PER_DAY = 1000

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5000
DEFAULT_PORT_END = 5010
TRUSTED_PROXY_IPS = frozenset({"127.0.0.1", "::1"})
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_ACTION = "check"

app = Flask(__name__)
_check_lock = threading.Lock()


def _current_utc_date():
    return datetime.now(timezone.utc).date()


def _is_truthy(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _is_loopback_host(host):
    cleaned = str(host or "").strip().lower()
    if cleaned in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def is_public_mode(host=None):
    """Return True when exposed publicly or configured with public/Turnstile/tunnel settings."""
    effective_host = (
        host
        or app.config.get("BIND_HOST")
        or os.environ.get("HOST", DEFAULT_HOST)
    )
    if not _is_loopback_host(effective_host):
        return True

    if (
        _is_truthy(os.environ.get("PUBLIC_MODE", ""))
        or _is_truthy(os.environ.get("TURNSTILE_REQUIRED", ""))
        or _is_truthy(os.environ.get("TRUST_CF_TUNNEL", ""))
        or bool(os.environ.get("TURNSTILE_SITEKEY", "").strip())
        or bool(os.environ.get("TURNSTILE_SECRET", "").strip())
        or bool(os.environ.get("TUNNEL_SHARED_SECRET", "").strip())
    ):
        return True

    return False


def get_limits(host=None):
    """Return (max_batch, max_per_ip_per_day, max_total_per_day) for the active mode."""
    if is_public_mode(host=host):
        return PUBLIC_MAX_BATCH, PUBLIC_MAX_PER_IP_PER_DAY, PUBLIC_MAX_TOTAL_PER_DAY
    return LOCAL_MAX_BATCH, LOCAL_MAX_PER_DAY, LOCAL_MAX_PER_DAY


class DailyQuota:
    """In-memory per-IP and global daily address counters, resetting each UTC day."""

    def __init__(self):
        self._lock = threading.Lock()
        self._day = _current_utc_date()
        self._total = 0
        self._by_ip = {}

    def consume(self, visitor_ip, count, ip_limit, total_limit, public_mode=False):
        today = _current_utc_date()
        with self._lock:
            if today != self._day:
                self._day = today
                self._total = 0
                self._by_ip.clear()

            if public_mode and self._total + count > total_limit:
                remaining = max(0, total_limit - self._total)
                return (
                    False,
                    "daily_total_limit",
                    total_limit,
                    remaining,
                    f"Daily service limit reached ({total_limit} addresses per day, {remaining} remaining today). Try again tomorrow.",
                )

            used_by_ip = self._by_ip.get(visitor_ip, 0)
            if used_by_ip + count > ip_limit:
                remaining = max(0, ip_limit - used_by_ip)
                msg = (
                    f"Daily limit for your IP reached ({ip_limit} addresses per day, {remaining} remaining today). Try again tomorrow."
                    if public_mode
                    else f"Daily limit reached ({ip_limit} addresses per day, {remaining} remaining today). Try again tomorrow."
                )
                return (
                    False,
                    "daily_ip_limit",
                    ip_limit,
                    remaining,
                    msg,
                )

            self._total += count
            self._by_ip[visitor_ip] = used_by_ip + count
            return True, None, None, None, None


_quota = DailyQuota()


def normalize_emails(raw_emails):
    """Trim, lowercase, and deduplicate email entries while preserving order."""
    seen = set()
    cleaned = []
    for item in raw_emails:
        if not isinstance(item, str):
            raise ValueError("Each email entry must be a string.")
        addr = item.strip().lower()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        cleaned.append(addr)
    return cleaned


def get_visitor_ip(req):
    """Read CF-Connecting-IP only when the request comes through the trusted tunnel."""
    remote_ip = req.remote_addr or "unknown"
    tunnel_secret = os.environ.get("TUNNEL_SHARED_SECRET", "")
    trust_tunnel = _is_truthy(os.environ.get("TRUST_CF_TUNNEL", "")) or bool(tunnel_secret)

    if not trust_tunnel or remote_ip not in TRUSTED_PROXY_IPS:
        return remote_ip

    if tunnel_secret:
        provided = req.headers.get("X-Tunnel-Secret", "")
        if not provided or not hmac.compare_digest(provided, tunnel_secret):
            return remote_ip

    cf_ip = req.headers.get("CF-Connecting-IP", "").strip()
    if not cf_ip:
        return remote_ip

    try:
        return str(ipaddress.ip_address(cf_ip))
    except ValueError:
        return remote_ip


def is_turnstile_enabled():
    return (
        _is_truthy(os.environ.get("PUBLIC_MODE", ""))
        or _is_truthy(os.environ.get("TURNSTILE_REQUIRED", ""))
        or bool(os.environ.get("TURNSTILE_SITEKEY", "").strip())
        or bool(os.environ.get("TURNSTILE_SECRET", "").strip())
    )


def verify_turnstile(token, visitor_ip):
    """Verify Cloudflare Turnstile token via siteverify. Fails closed on any error."""
    secret = os.environ.get("TURNSTILE_SECRET", "").strip()
    expected_hostnames = {
        h.strip().lower()
        for h in os.environ.get("TURNSTILE_HOSTNAMES", "").split(",")
        if h.strip()
    }
    if not secret or not expected_hostnames:
        return False, "Turnstile verification is not configured on this server."

    if not isinstance(token, str) or not (0 < len(token) <= 2048):
        return False, "Please complete the Turnstile security check."

    form_data = urllib.parse.urlencode(
        {"secret": secret, "response": token, "remoteip": visitor_ip}
    ).encode("utf-8")
    req = urllib.request.Request(
        TURNSTILE_VERIFY_URL,
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            status_code = getattr(resp, "status", 200)
            if not (200 <= status_code < 300):
                return False, "Security verification failed. Please try again."
            result = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return False, "Security verification failed. Please try again."

    if not isinstance(result, dict):
        return False, "Security verification failed. Please try again."

    hostname = str(result.get("hostname", "")).strip().lower()
    if (
        result.get("success") is not True
        or result.get("action") != TURNSTILE_ACTION
        or hostname not in expected_hostnames
    ):
        return False, "Security verification failed. Please try again."

    return True, None


@app.get("/")
def index():
    max_batch, max_per_ip, max_total = get_limits()
    return render_template(
        "index.html",
        max_batch=max_batch,
        max_per_ip_per_day=max_per_ip,
        max_total_per_day=max_total,
        public_mode="1" if is_public_mode() else "0",
        turnstile_sitekey=os.environ.get("TURNSTILE_SITEKEY", "").strip(),
    )


@app.post("/api/check")
def api_check():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("emails"), list):
        return (
            jsonify(
                {
                    "error": "Request body must be JSON with an 'emails' list.",
                    "code": "invalid_payload",
                }
            ),
            400,
        )

    try:
        emails = normalize_emails(data["emails"])
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "invalid_payload"}), 400

    if not emails:
        return (
            jsonify(
                {
                    "error": "Please provide at least one email address.",
                    "code": "empty_emails",
                }
            ),
            400,
        )

    max_batch, max_per_ip, max_total = get_limits()
    public_mode = is_public_mode()

    if len(emails) > max_batch:
        return (
            jsonify(
                {
                    "error": f"Too many addresses ({len(emails)}). Maximum {max_batch} per check.",
                    "code": "max_batch",
                    "limit": max_batch,
                }
            ),
            400,
        )

    visitor_ip = get_visitor_ip(request)

    if is_turnstile_enabled():
        ok, err_msg = verify_turnstile(data.get("cf-turnstile-response"), visitor_ip)
        if not ok:
            return jsonify({"error": err_msg, "code": "turnstile_failed"}), 403

    if not _check_lock.acquire(blocking=False):
        return jsonify({"error": "Another check is running", "code": "busy"}), 429

    try:
        allowed, err_code, limit, remaining, err_msg = _quota.consume(
            visitor_ip,
            len(emails),
            ip_limit=max_per_ip,
            total_limit=max_total,
            public_mode=public_mode,
        )
        if not allowed:
            _check_lock.release()
            return (
                jsonify(
                    {
                        "error": err_msg,
                        "code": err_code,
                        "limit": limit,
                        "remaining": remaining,
                    }
                ),
                429,
            )

        def generate():
            try:
                for email, status, detail in check_batch(emails):
                    yield (
                        json.dumps(
                            {"email": email, "status": status, "detail": detail},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
            finally:
                _check_lock.release()

        return Response(
            generate(),
            status=200,
            mimetype="application/x-ndjson",
            headers={
                "Cache-Control": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except Exception:
        _check_lock.release()
        raise


def _load_dotenv(path=".env"):
    """Load simple KEY=VALUE lines from an optional local .env file without extra deps."""
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, val)


def _ensure_port_available(host, port):
    """Raise OSError if another listener is already bound to (host, port), including Windows SO_REUSEADDR."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((host, port))


def bind_server(host, start_port=DEFAULT_PORT, end_port=DEFAULT_PORT_END):
    """Bind Waitress on the first available port in [start_port, end_port]."""
    last_err = None
    for port in range(start_port, end_port + 1):
        try:
            _ensure_port_available(host, port)
            server = create_server(app, host=host, port=port, threads=4)
            return server, port
        except OSError as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    raise OSError("No available ports in range.")


def _safe_print(text):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass
    print(text, flush=True)


def main():
    _load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

    parser = argparse.ArgumentParser(description="Gmail Status Checker")
    parser.add_argument("--host", default=os.environ.get("HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("PORT", DEFAULT_PORT))
    )
    parser.add_argument(
        "--open", action="store_true", help="Open browser once server is ready"
    )
    args = parser.parse_args()

    app.config["BIND_HOST"] = args.host
    end_port = DEFAULT_PORT_END if args.port == DEFAULT_PORT else args.port
    try:
        server, chosen_port = bind_server(args.host, start_port=args.port, end_port=end_port)
    except OSError as exc:
        _safe_print(f"Failed to start server: {exc}")
        _safe_print("服务启动失败，请检查端口 5000-5010 是否被占用。")
        raise SystemExit(1)

    connect_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{connect_host}:{chosen_port}"
    _safe_print(f"Gmail Status Checker running at {url}")
    _safe_print(f"服务已启动，访问地址: {url}")
    _safe_print("Press Ctrl+C to stop. / 关闭此窗口或按 Ctrl+C 即可停止运行。")

    if args.open:
        webbrowser.open(url)

    try:
        server.run()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        _safe_print(f"Server stopped with an error: {exc}")
        _safe_print("服务异常退出，请查看上方报错信息。")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
