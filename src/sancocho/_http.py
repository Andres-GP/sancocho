"""HTTP plumbing shared by every client: retries, headers and incomplete TLS chains."""

from __future__ import annotations

import ssl
import time
from collections.abc import Mapping
from importlib.resources import files

import httpx

from sancocho.errors import SourceError

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def user_agent() -> str:
    """How the library introduces itself to the sources."""
    from sancocho import __version__

    return f"sancocho/{__version__} (+https://github.com/Andres-GP/sancocho)"


def tls_context() -> ssl.SSLContext:
    """A verifying TLS context that also knows two missing intermediate certificates.

    The servers of Banco de la República and Supersociedades do not send theirs, so Python
    rejects them although browsers do not. Both chain to roots every system already trusts,
    and verification stays on.
    """
    context = httpx.create_ssl_context()
    for name in ("geotrust-ev-rsa-ca-g2.pem", "supersociedades.pem"):
        cert = files("sancocho").joinpath("certs", name).read_text(encoding="ascii")
        context.load_verify_locations(cadata=cert)
    return context


def get(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str | int] | None = None,
    *,
    max_retries: int,
) -> httpx.Response:
    """GET with exponential backoff on rate limits, server errors and lost connections."""
    delay = 1.0
    for attempt in range(max_retries + 1):
        try:
            response = client.get(url, params=dict(params) if params else None)
        except httpx.TransportError as exc:
            if attempt == max_retries:
                raise SourceError(f"could not reach {client.base_url}: {exc}") from exc
        else:
            if response.status_code < 400:
                return response
            if response.status_code not in RETRY_STATUS or attempt == max_retries:
                raise SourceError(
                    f"{url} answered {response.status_code}: {response.text[:200]}",
                    status_code=response.status_code,
                )
        time.sleep(delay)
        delay *= 2
    raise AssertionError("unreachable")  # pragma: no cover
