from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, patch

from aituber.vtube.vts_client import VTubeStudioClient, VTSConfig


async def test_request_token_default_timeout_is_30s() -> None:
    client = VTubeStudioClient(VTSConfig())
    mock_resp = {"data": {"authenticationToken": "tok-abc"}}
    with patch.object(
        client, "_send_request", new=AsyncMock(return_value=mock_resp)
    ) as send:
        token = await client.request_token()
    assert token == "tok-abc"
    _args, kwargs = send.call_args
    assert kwargs.get("timeout") == 30.0


async def test_request_token_custom_timeout() -> None:
    client = VTubeStudioClient(VTSConfig())
    mock_resp = {"data": {"authenticationToken": "tok-abc"}}
    with patch.object(
        client, "_send_request", new=AsyncMock(return_value=mock_resp)
    ) as send:
        await client.request_token(timeout=5.0)
    _args, kwargs = send.call_args
    assert kwargs.get("timeout") == 5.0


def test_send_request_default_timeout_is_10s_backward_compat() -> None:
    sig = inspect.signature(VTubeStudioClient._send_request)
    timeout_param = sig.parameters.get("timeout")
    assert timeout_param is not None
    assert timeout_param.default == 10.0
    assert timeout_param.kind == inspect.Parameter.KEYWORD_ONLY
