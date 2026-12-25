import importlib
import socket
import sys

MX_HOST = "gmail-smtp-in.l.google.com"
MIN_PYTHON = (3, 10)
REQUIRED_PACKAGES = ("flask", "waitress")


def check_python_version(version_info=None):
    ver = tuple(version_info or sys.version_info[:3])
    label = f"{ver[0]}.{ver[1]}.{ver[2]}"
    if ver[:2] < MIN_PYTHON:
        return False, f"Python {label} is too old (need >= 3.10, recommended 3.13)."
    return True, f"Python {label} ({sys.executable})"


def check_packages(importer=importlib.import_module):
    missing = []
    for pkg in REQUIRED_PACKAGES:
        try:
            importer(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        return (
            False,
            f"Missing packages: {', '.join(missing)}. Run start.bat to auto-install, or run: pip install -r requirements.txt",
        )
    return True, f"Packages OK: {', '.join(REQUIRED_PACKAGES)}"


def check_local_ports(start_port=5000, end_port=5010):
    for port in range(start_port, end_port + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                sock.bind(("127.0.0.1", port))
                return True, port, f"Local port {port} is available."
            except OSError:
                continue
    return False, None, f"All local ports {start_port}-{end_port} are in use."


def check_port_25(host=MX_HOST, timeout=8):
    try:
        with socket.create_connection((host, 25), timeout=timeout) as sock:
            banner = sock.recv(512).decode("utf-8", "ignore").strip()
            first_line = banner.splitlines()[0] if banner else "Connected"
            return True, f"Outbound port 25 to {host} is open ({first_line})."
    except OSError as exc:
        return False, f"Outbound port 25 to {host} failed ({type(exc).__name__})."


def main():
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass
    print("=== Gmail Status Checker Environment Check / 环境检测 ===")
    ok_py, msg_py = check_python_version()
    ok_pkg, msg_pkg = check_packages()
    ok_port, _, msg_port = check_local_ports()
    ok_p25, msg_p25 = check_port_25()

    print(f"[{'PASS' if ok_py else 'FAIL'}] {msg_py}")
    print(f"[{'PASS' if ok_pkg else 'FAIL'}] {msg_pkg}")
    print(f"[{'PASS' if ok_port else 'FAIL'}] {msg_port}")
    print(f"[{'PASS' if ok_p25 else 'WARN'}] {msg_p25}")

    if not ok_py or not ok_pkg or not ok_port:
        print("\nEnvironment is NOT ready. See FAIL lines above.")
        print("环境尚未就绪，请根据上方 FAIL 提示处理，或直接下载免安装压缩包版本。")
        return 1

    if not ok_p25:
        print("\nPython and app packages are ready, but your current network blocks port 25.")
        print("Try another network. If you use a VPN, turn it off and try again.")
        print("程序运行环境正常，但当前网络屏蔽了 25 端口（检测将无法连接 Google）。请换一个网络再试；如果您正在使用 VPN，请关闭后再试。")
        return 0

    print("\nAll checks passed! You can run start.bat (or Start.bat) now.")
    print("所有检测通过！现在可以直接双击 start.bat（或免安装包中的 Start.bat）运行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
