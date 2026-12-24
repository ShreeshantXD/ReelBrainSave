import socket

import uvicorn

from app.config import get_settings


def lan_addresses() -> list[str]:
    """Best-effort IPv4 addresses this laptop can be reached on from the phone (default route first)."""
    addresses: list[str] = []

    def add(ip: str) -> None:
        if ip and not ip.startswith("127.") and ip not in addresses:
            addresses.append(ip)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))  # no packet is sent; just picks the default-route interface
            add(sock.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    return addresses


def main() -> None:
    settings = get_settings()
    if settings.host in ("0.0.0.0", "::"):
        print(f"ReelBrainSave running at http://127.0.0.1:{settings.port}")
        for ip in lan_addresses():
            print(f"  from your phone (same Wi-Fi): http://{ip}:{settings.port}")
    else:
        print(f"ReelBrainSave running at http://{settings.host}:{settings.port}")
        print("  to share from the phone app, set HOST=0.0.0.0 in .env")
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
