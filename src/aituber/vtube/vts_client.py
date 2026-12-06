from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class VTSConfig:
    websocket_url: str = "ws://localhost:8001"
    plugin_name: str = "AItuber Controller"
    developer: str = "local"
    token_path: str | None = "./data/vtube_studio_token.txt"


class VTubeStudioClient:
    """VTube Studio Public API client.

    Implements the official token request/authentication flow, hotkey execution,
    and InjectParameterDataRequest for mouth/parameter control. VTS must have
    "Allow Plugin API access" enabled.
    """

    api_name = "VTubeStudioPublicAPI"
    api_version = "1.0"

    def __init__(self, config: VTSConfig | None = None) -> None:
        self.config = config or VTSConfig()
        self.websocket: Any = None
        self.authentication_token: str | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._reader_task: asyncio.Task[None] | None = None

    async def connect(self, *, auth_timeout_sec: float = 30.0) -> None:
        import websockets  # type: ignore

        self.websocket = await websockets.connect(self.config.websocket_url)
        self._reader_task = asyncio.create_task(self._reader())
        self.authentication_token = self._load_token()
        if self.authentication_token is None:
            self.authentication_token = await self.request_token(timeout=auth_timeout_sec)
            self._save_token(self.authentication_token)
        await self.authenticate(self.authentication_token)

    async def close(self) -> None:
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
        if self.websocket:
            await self.websocket.close()
            self.websocket = None

    async def request_token(self, *, timeout: float = 30.0) -> str:
        payload = self._base_request("AuthenticationTokenRequest", data={
            "pluginName": self.config.plugin_name,
            "pluginDeveloper": self.config.developer,
        })
        response = await self._send_request(payload, timeout=timeout)
        data = response.get("data", {})
        token = data.get("authenticationToken")
        if not token:
            raise RuntimeError(f"VTube Studio did not return authenticationToken: {response}")
        return str(token)

    async def authenticate(self, token: str) -> bool:
        payload = self._base_request("AuthenticationRequest", data={
            "pluginName": self.config.plugin_name,
            "pluginDeveloper": self.config.developer,
            "authenticationToken": token,
        })
        response = await self._send_request(payload)
        data = response.get("data", {})
        if data.get("authenticated") is False:
            raise RuntimeError(f"VTube Studio authentication failed: {response}")
        return bool(data.get("authenticated", True))

    async def list_hotkeys(self) -> list[dict[str, Any]]:
        response = await self._send_request(self._base_request("HotkeysInCurrentModelRequest", data={}))
        return list(response.get("data", {}).get("availableHotkeys", []))

    async def trigger_hotkey(self, hotkey_id: str, *, item_instance_id: str | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {"hotkeyID": hotkey_id}
        if item_instance_id:
            data["itemInstanceID"] = item_instance_id
        return await self._send_request(self._base_request("HotkeyTriggerRequest", data=data))

    async def set_expression_by_emotion(self, emotion: str, mapping: dict[str, str] | None = None) -> None:
        hotkey_id = (mapping or {}).get(emotion, emotion)
        await self.trigger_hotkey(hotkey_id)

    async def inject_parameters(self, parameter_values: list[dict[str, float | int | str]], *, face_found: bool = False, mode: str = "set") -> dict[str, Any]:
        data = {
            "faceFound": face_found,
            "mode": mode,
            "parameterValues": parameter_values,
        }
        return await self._send_request(self._base_request("InjectParameterDataRequest", data=data))

    async def set_mouth_open(self, value: float, *, parameter_id: str = "ParamMouthOpenY") -> None:
        await self.inject_parameters([{"id": parameter_id, "value": float(value), "weight": 1.0}])

    def _base_request(self, message_type: str, *, data: dict[str, Any]) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "apiVersion": self.api_version,
            "requestID": str(uuid.uuid4()),
            "messageType": message_type,
            "data": data,
        }

    async def _send_request(
        self,
        payload: dict[str, Any],
        *,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        if not self.websocket:
            raise RuntimeError("VTube Studio is not connected")
        request_id = payload.get("requestID") or str(uuid.uuid4())
        payload["requestID"] = request_id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[str(request_id)] = fut
        await self.websocket.send(json.dumps(payload))
        response = await asyncio.wait_for(fut, timeout=timeout)
        if response.get("messageType") == "APIError":
            raise RuntimeError(f"VTube Studio APIError: {response.get('data')}")
        return response

    async def _reader(self) -> None:
        assert self.websocket is not None
        async for raw in self.websocket:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            request_id = msg.get("requestID")
            fut = self._pending.pop(str(request_id), None) if request_id is not None else None
            if fut and not fut.done():
                fut.set_result(msg)

    def _load_token(self) -> str | None:
        if not self.config.token_path:
            return None
        path = Path(self.config.token_path)
        if not path.exists():
            return None
        token = path.read_text(encoding="utf-8").strip()
        return token or None

    def _save_token(self, token: str) -> None:
        if not self.config.token_path:
            return
        path = Path(self.config.token_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token, encoding="utf-8")
