"""Non-invasive OBS Studio profile, scene collection, and obs-websocket provisioner."""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from src.core.bootstrap import detect_gpu_encoder, get_obs_config_dir_for_exe
from src.storage.config import AppSettings

logger = logging.getLogger(__name__)


@dataclass
class OBSProvisionResult:
    obs_appdata: Path
    websocket_config_path: Path
    profile_ini_path: Path
    scene_json_path: Path
    backup_created: bool
    notes: list[str]


def get_default_obs_appdata() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "obs-studio"


class OBSProvisioner:
    """Prepares an isolated OBS Profile, Scene Collection, and WebSocket config."""

    def __init__(
        self, obs_appdata: Path | None = None, obs_exe: str = ""
    ) -> None:
        if obs_appdata is not None:
            self.obs_appdata = obs_appdata
        else:
            portable_cfg = get_obs_config_dir_for_exe(obs_exe)
            self.obs_appdata = portable_cfg or get_default_obs_appdata()

    def is_websocket_enabled(self) -> bool:
        ws_cfg = self.obs_appdata / "plugin_config" / "obs-websocket" / "config.json"
        if not ws_cfg.is_file():
            return False
        try:
            data = json.loads(ws_cfg.read_text(encoding="utf-8"))
            return bool(data.get("server_enabled", False))
        except Exception:
            return False

    def provision(self, settings: AppSettings) -> OBSProvisionResult:
        """Create/update isolated WeMeetAutoRec OBS profile & scene, and enable obs-websocket."""
        notes: list[str] = []
        backup_created = False

        # 1. Enable obs-websocket in plugin_config/obs-websocket/config.json (with .bak backup)
        ws_dir = self.obs_appdata / "plugin_config" / "obs-websocket"
        ws_dir.mkdir(parents=True, exist_ok=True)
        ws_cfg_path = ws_dir / "config.json"

        ws_data: dict[str, object] = {}
        if ws_cfg_path.is_file():
            try:
                ws_data = json.loads(ws_cfg_path.read_text(encoding="utf-8"))
            except Exception:
                ws_data = {}
            bak_path = ws_cfg_path.with_suffix(".json.wemeet.bak")
            if not bak_path.exists():
                shutil.copy2(ws_cfg_path, bak_path)
                backup_created = True
                notes.append(f"已备份原 obs-websocket 配置至 {bak_path.name}")

        ws_data.setdefault("alerts_enabled", False)
        ws_data.setdefault("auth_required", True)
        ws_data.setdefault("first_load", False)
        ws_data.setdefault("server_port", 4455)
        if not ws_data.get("server_password"):
            ws_data["server_password"] = settings.ensure_obs_password()
        ws_data["server_enabled"] = True

        ws_cfg_path.write_text(
            json.dumps(ws_data, ensure_ascii=False, indent=4), encoding="utf-8"
        )
        notes.append("已启用 obs-websocket 服务（工具启动 OBS 时使用独立端口覆盖）")

        # 2. Isolated OBS Profile: WeMeetAutoRec
        profile_dir = (
            self.obs_appdata / "basic" / "profiles" / settings.obs_profile_name
        )
        profile_dir.mkdir(parents=True, exist_ok=True)
        profile_ini_path = profile_dir / "basic.ini"
        output_dir = str(settings.ensure_output_dir()).replace("\\", "/")

        if settings.obs_encoder and settings.obs_encoder != "auto":
            rec_encoder = settings.obs_encoder
        elif settings.prefer_nvenc:
            rec_encoder = detect_gpu_encoder().recommended_obs_encoder
        else:
            rec_encoder = "obs_x264"

        simple_enc_map = {
            "jim_nvenc": "nvenc",
            "obs_qsv11": "qsv",
            "h264_texture_amf": "amd",
            "obs_x264": "x264",
        }
        simple_encoder = simple_enc_map.get(rec_encoder, "x264")
        basic_ini_content = "\n".join(
            [
                "[General]",
                f"Name={settings.obs_profile_name}",
                "",
                "[Video]",
                f"BaseCX={settings.video_width}",
                f"BaseCY={settings.video_height}",
                f"OutputCX={settings.video_width}",
                f"OutputCY={settings.video_height}",
                "FPSType=0",
                f"FPSCommon={settings.video_fps}",
                "ScaleType=bicubic",
                "",
                "[Audio]",
                "SampleRate=48000",
                "ChannelSetup=Stereo",
                "",
                "[Output]",
                "Mode=Advanced",
                "",
                "[AdvOut]",
                "TrackIndex=1",
                "RecType=Standard",
                f"RecFilePath={output_dir}",
                "RecFormat2=mkv",
                f"RecEncoder={rec_encoder}",
                "RecTracks=1",
                "RecSplitFileType=Time",
                "",
                "[SimpleOutput]",
                f"FilePath={output_dir}",
                "RecFormat2=mkv",
                "RecQuality=Small",
                f"RecEncoder={simple_encoder}",
                "",
            ]
        )
        profile_ini_path.write_text(basic_ini_content, encoding="utf-8")

        # Encoder tuning file for NVENC / QSV / AMF / x264
        rec_enc_json = profile_dir / "recordEncoder.json"
        if rec_encoder == "jim_nvenc":
            enc_cfg = {
                "rate_control": "CQP",
                "cqp": int(settings.video_cqp),
                "preset2": "p4",
                "profile": "high",
                "multipass": "qres",
            }
        elif rec_encoder == "obs_qsv11":
            enc_cfg = {
                "rate_control": "ICQ",
                "icq_quality": int(settings.video_cqp),
                "target_usage": "TU4",
                "profile": "high",
            }
        elif rec_encoder == "h264_texture_amf":
            enc_cfg = {
                "rate_control": "CQP",
                "cqp": int(settings.video_cqp),
                "preset": "balanced",
                "profile": "high",
            }
        else:
            enc_cfg = {
                "rate_control": "CRF",
                "crf": int(settings.video_cqp),
                "preset": "veryfast",
                "profile": "high",
            }
        rec_enc_json.write_text(
            json.dumps(enc_cfg, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        notes.append(
            f"已创建独立 OBS 配置档案 {settings.obs_profile_name}（{settings.video_width}x{settings.video_height}@{settings.video_fps}fps, {rec_encoder}, MKV）"
        )

        # 3. Isolated OBS Scene Collection: WeMeetAutoRec (no global desktop audio!)
        scenes_dir = self.obs_appdata / "basic" / "scenes"
        scenes_dir.mkdir(parents=True, exist_ok=True)
        scene_json_path = scenes_dir / f"{settings.obs_collection_name}.json"

        scene_doc = {
            "current_program_scene": settings.obs_scene_name,
            "current_scene": settings.obs_scene_name,
            "name": settings.obs_collection_name,
            "scene_order": [{"name": settings.obs_scene_name}],
            "sources": [
                {
                    "id": "scene",
                    "name": settings.obs_scene_name,
                    "settings": {"id_counter": 1, "items": []},
                    "versioned_id": "scene",
                }
            ],
            "transitions": [],
        }
        scene_json_path.write_text(
            json.dumps(scene_doc, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        notes.append(
            f"已创建独立场景集合 {settings.obs_collection_name}（关闭全局桌面音频，仅隔离采集腾讯会议）"
        )

        return OBSProvisionResult(
            obs_appdata=self.obs_appdata,
            websocket_config_path=ws_cfg_path,
            profile_ini_path=profile_ini_path,
            scene_json_path=scene_json_path,
            backup_created=backup_created,
            notes=notes,
        )
