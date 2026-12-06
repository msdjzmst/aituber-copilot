from __future__ import annotations

from aituber.vtube.vts_client import VTubeStudioClient, VTSConfig


def test_vts_base_request_shape() -> None:
    client = VTubeStudioClient(VTSConfig(plugin_name="AItuber Controller", developer="local"))
    payload = client._base_request("HotkeyTriggerRequest", data={"hotkeyID": "happy"})
    assert payload["apiName"] == "VTubeStudioPublicAPI"
    assert payload["apiVersion"] == "1.0"
    assert payload["messageType"] == "HotkeyTriggerRequest"
    assert payload["data"]["hotkeyID"] == "happy"
    assert payload["requestID"]
