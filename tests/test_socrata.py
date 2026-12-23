import httpx
import pytest
import respx

from sancocho import SocrataClient, SourceError


def test_pages_until_short_page(client: SocrataClient, mock_api: respx.MockRouter) -> None:
    route = mock_api.get("/resource/abcd-1234.json").mock(
        side_effect=[
            httpx.Response(200, json=[{"a": 1}, {"a": 2}]),
            httpx.Response(200, json=[{"a": 3}]),
        ]
    )
    assert [r["a"] for r in client.iter_rows("abcd-1234")] == [1, 2, 3]
    first, second = (call.request.url.params for call in route.calls)
    assert first["$offset"] == "0"
    assert second["$offset"] == "2"
    assert first["$order"] == ":id"


def test_retries_rate_limit_then_succeeds(
    client: SocrataClient, mock_api: respx.MockRouter
) -> None:
    mock_api.get("/resource/abcd-1234.json").mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json=[])]
    )
    assert client.query("abcd-1234", {}) == []


def test_gives_up_after_max_retries(client: SocrataClient, mock_api: respx.MockRouter) -> None:
    mock_api.get("/resource/abcd-1234.json").mock(return_value=httpx.Response(503))
    with pytest.raises(SourceError) as err:
        client.query("abcd-1234", {})
    assert err.value.status_code == 503


def test_client_errors_are_not_retried(client: SocrataClient, mock_api: respx.MockRouter) -> None:
    route = mock_api.get("/resource/abcd-1234.json").mock(return_value=httpx.Response(400))
    with pytest.raises(SourceError):
        client.query("abcd-1234", {})
    assert route.call_count == 1


def test_network_failure_becomes_source_error(
    client: SocrataClient, mock_api: respx.MockRouter
) -> None:
    mock_api.get("/resource/abcd-1234.json").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(SourceError, match="could not reach"):
        client.query("abcd-1234", {})


@pytest.mark.parametrize("payload", ["not json", '{"error": true}'])
def test_rejects_unexpected_payloads(
    client: SocrataClient, mock_api: respx.MockRouter, payload: str
) -> None:
    mock_api.get("/resource/abcd-1234.json").mock(return_value=httpx.Response(200, text=payload))
    with pytest.raises(SourceError):
        client.query("abcd-1234", {})


@pytest.mark.parametrize("bad", ["", "abcd1234", "../etc", "ABCD-1234 "])
def test_rejects_invalid_dataset_ids(client: SocrataClient, bad: str) -> None:
    with pytest.raises(ValueError, match="dataset id"):
        client.query(bad, {})


def test_sends_app_token_from_env(
    monkeypatch: pytest.MonkeyPatch, mock_api: respx.MockRouter
) -> None:
    monkeypatch.setenv("SANCOCHO_SOCRATA_APP_TOKEN", "secret")
    route = mock_api.get("/resource/abcd-1234.json").mock(return_value=httpx.Response(200, json=[]))
    with SocrataClient() as c:
        c.query("abcd-1234", {})
    request = route.calls.last.request
    assert request.headers["X-App-Token"] == "secret"
    assert request.headers["User-Agent"].startswith("sancocho/")


def test_page_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="page_size"):
        SocrataClient(page_size=0)
