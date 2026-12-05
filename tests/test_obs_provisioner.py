"""Tests for isolated OBS provisioning and backup behavior."""

import json
from pathlib import Path

from src.recorder.obs_provisioner import OBSProvisioner
from src.storage.config import AppSettings


def test_obs_provisioner_creates_backup_and_isolated_configs(tmp_path: Path):
    fake_appdata = tmp_path / "obs-studio"
    ws_dir = fake_appdata / "plugin_config" / "obs-websocket"
    ws_dir.mkdir(parents=True)
    ws_cfg = ws_dir / "config.json"
    ws_cfg.write_text(
        json.dumps(
            {
                "server_enabled": False,
                "server_port": 4455,
                "auth_required": True,
                "server_password": "original_user_pwd",
            }
        ),
        encoding="utf-8",
    )

    settings = AppSettings(
        output_dir=str(tmp_path / "recordings"),
        obs_profile_name="WeMeetAutoRec",
        obs_collection_name="WeMeetAutoRec",
        obs_scene_name="WeMeetScene",
        prefer_nvenc=True,
    )
    prov = OBSProvisioner(obs_appdata=fake_appdata)
    assert prov.is_websocket_enabled() is False

    res = prov.provision(settings)
    assert res.backup_created is True
    assert (ws_dir / "config.json.wemeet.bak").is_file()
    assert prov.is_websocket_enabled() is True

    patched = json.loads(ws_cfg.read_text(encoding="utf-8"))
    assert patched["server_enabled"] is True
    assert patched["server_port"] == 4455
    assert patched["server_password"] == "original_user_pwd"

    ini_text = res.profile_ini_path.read_text(encoding="utf-8")
    assert "RecFormat2=mkv" in ini_text
    assert "RecEncoder=jim_nvenc" in ini_text

    scene_doc = json.loads(res.scene_json_path.read_text(encoding="utf-8"))
    assert scene_doc["name"] == "WeMeetAutoRec"
    assert scene_doc["current_program_scene"] == "WeMeetScene"
