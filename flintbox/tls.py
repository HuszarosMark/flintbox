"""Certificates of HTTPS model servers: the ones Windows trusts (a company's own authority too), the public ones, or one
certificate that the user has confirmed for a connection (provider["cert"], PEM)."""
from __future__ import annotations

import functools
import ssl
from urllib.parse import urlparse


@functools.lru_cache(maxsize=32)
def context(cert: str = "") -> ssl.SSLContext:
    if cert:  # exactly this certificate, under whatever name or address the server is reached
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        c.load_verify_locations(cadata=cert)
        c.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        c.check_hostname = False
        return c
    c = ssl.create_default_context()
    import certifi
    c.load_verify_locations(certifi.where())
    return c


def verify(provider: dict | None = None, url: str = ""):
    """For httpx' `verify`. Plain http needs no certificates, and loading them takes a tenth of a second."""
    p = provider or {}
    return context(p.get("cert") or "") if urlparse((url or p.get("base_url") or "").strip()).scheme != "http" else False


def untrusted(error: BaseException | str) -> bool:
    return "CERTIFICATE_VERIFY_FAILED" in str(error)


def presented(url: str) -> dict | None:
    """The certificate a server shows, for the user to compare: {"pem", "names", "until", "fingerprint"}."""
    import tempfile
    from pathlib import Path

    from .serve import cert_info
    u = urlparse(url)
    try:
        pem = ssl.get_server_certificate((u.hostname, u.port or 443), timeout=5)
    except (OSError, ValueError):
        return None
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "c.pem"
        f.write_text(pem, encoding="ascii")
        info = cert_info(f)
    return {"pem": pem, **info} if info else None
