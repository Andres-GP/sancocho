"""Minimal, typed client for Socrata (SODA 2.1) portals such as datos.gov.co.

It handles paging, retries with exponential backoff and the optional app token.
Datasets are addressed by their four-by-four id, for example ``pfdp-zks5``.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator, Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from sancocho.errors import SourceError

DATOS_GOV_CO = "https://www.datos.gov.co"
APP_TOKEN_ENV = "SANCOCHO_SOCRATA_APP_TOKEN"

_DATASET_ID = re.compile(r"^[a-z0-9]{4}-[a-z0-9]{4}$")
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

Row = dict[str, Any]


def _user_agent() -> str:
    from sancocho import __version__

    return f"sancocho/{__version__} (+https://github.com/Andres-GP/sancocho)"


class SocrataClient:
    """Read rows from a Socrata portal.

    Args:
        base_url: Portal root. Defaults to datos.gov.co.
        app_token: Optional Socrata app token. Raises the rate limit a lot.
            Falls back to the ``SANCOCHO_SOCRATA_APP_TOKEN`` environment variable.
        timeout: Seconds to wait for each request.
        max_retries: Attempts for rate-limited or failing requests.
        page_size: Rows requested per page when iterating.
        transport: Optional httpx transport, useful for tests.
    """

    def __init__(
        self,
        base_url: str = DATOS_GOV_CO,
        *,
        app_token: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 4,
        page_size: int = 50_000,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if page_size < 1:
            raise ValueError("page_size must be positive")
        token = app_token or os.environ.get(APP_TOKEN_ENV)
        headers = {"User-Agent": _user_agent(), "Accept": "application/json"}
        if token:
            headers["X-App-Token"] = token
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )
        self._max_retries = max_retries
        self._page_size = page_size

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._client.close()

    def query(self, dataset: str, params: Mapping[str, str | int]) -> list[Row]:
        """Run one SoQL request and return its rows.

        Args:
            dataset: Four-by-four dataset id.
            params: SoQL parameters, for example ``{"$where": "nit = 1", "$limit": 10}``.
        """
        if not _DATASET_ID.match(dataset):
            raise ValueError(f"not a Socrata dataset id: {dataset!r}")
        response = self._get(f"/resource/{dataset}.json", params)
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError(f"{dataset}: response is not JSON") from exc
        if not isinstance(payload, list):
            raise SourceError(f"{dataset}: expected a list of rows, got {type(payload).__name__}")
        return payload

    def iter_rows(
        self, dataset: str, params: Mapping[str, str | int] | None = None
    ) -> Iterator[Row]:
        """Yield every row that matches ``params``, page by page.

        Rows are ordered by Socrata's internal ``:id`` unless ``$order`` is given,
        so paging is stable even while the dataset is being updated.
        """
        base = dict(params or {})
        base.setdefault("$order", ":id")
        offset = 0
        while True:
            page = self.query(dataset, {**base, "$limit": self._page_size, "$offset": offset})
            yield from page
            if len(page) < self._page_size:
                return
            offset += self._page_size

    def _get(self, path: str, params: Mapping[str, str | int]) -> httpx.Response:
        delay = 1.0
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(path, params=dict(params))
            except httpx.TransportError as exc:
                if attempt == self._max_retries:
                    raise SourceError(f"could not reach {self._client.base_url}: {exc}") from exc
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in _RETRY_STATUS or attempt == self._max_retries:
                    raise SourceError(
                        f"{path} answered {response.status_code}: {response.text[:200]}",
                        status_code=response.status_code,
                    )
            time.sleep(delay)
            delay *= 2
        raise AssertionError("unreachable")  # pragma: no cover
