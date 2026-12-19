import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


def _get_config_path() -> Path:
    # PyInstaller 打包后 config.json 放在 exe 同目录
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "config.json"
    return Path(__file__).resolve().parent.parent / "config.json"


CONFIG_PATH = _get_config_path()


@dataclass
class ChakraSlot:
    x_ratio: float = 0.10
    y_ratio: float = 0.08
    spacing: float = 0.025


@dataclass
class Config:
    left_offset: tuple[int, int] = (10, 10)
    right_offset: tuple[int, int] = (-90, 10)
    left_fullscreen_offset: tuple[int, int] = (12, 96)
    right_fullscreen_offset: tuple[int, int] = (-148, 96)
    left_chakra: ChakraSlot = field(default_factory=lambda: ChakraSlot(0.11, 0.116, 0.016))
    right_chakra: ChakraSlot = field(default_factory=lambda: ChakraSlot(0.842, 0.116, 0.016))
    brightness_threshold: int = 128
    sample_radius: int = 2
    debounce_frames: int = 4
    trigger_frames: int = 2
    confirmation_ms: int = 150
    detection_mode: str = "luminance"
    energy_bar_y_offset: int = 20
    energy_bar_names: list[str] = field(default_factory=lambda: ["波风水门九喇嘛连接"])
    ocr_region_left: dict = field(default_factory=lambda: {"x_ratio": 0.02, "y_ratio": 0.13, "width_ratio": 0.10, "height_ratio": 0.04})
    ocr_region_right: dict = field(default_factory=lambda: {"x_ratio": 0.80, "y_ratio": 0.13, "width_ratio": 0.10, "height_ratio": 0.04})
    debug_mode: bool = False


def _parse_chakra(data: dict, key: str, defaults: ChakraSlot) -> ChakraSlot:
    slot = data.get(key, {})
    if not isinstance(slot, dict):
        return defaults
    return ChakraSlot(
        x_ratio=float(slot.get("x_ratio", defaults.x_ratio)),
        y_ratio=float(slot.get("y_ratio", defaults.y_ratio)),
        spacing=float(slot.get("spacing", defaults.spacing)),
    )


def _fullscreen_offset(data, key, default):
    value = data.get(key, default)
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(isinstance(item, int) and not isinstance(item, bool) for item in value):
        return default
    return tuple(value)


def load_config() -> Config:
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)

            left = tuple(data.get("left_offset", data.get("left_overlay", (10, 10))))
            right = tuple(data.get("right_offset", data.get("right_overlay", (-90, 10))))
            left_full = _fullscreen_offset(data, "left_fullscreen_offset", (12, 96))
            right_full = _fullscreen_offset(data, "right_fullscreen_offset", (-148, 96))
            threshold = data.get("brightness_threshold", 128)
            sample_radius = data.get("sample_radius", 2)
            debounce = data.get("debounce_frames", 4)
            trigger = data.get("trigger_frames", 2)
            confirmation = data.get("confirmation_ms", 150)
            # Migrate only the old factory profile, retaining manual calibration and UI offsets.
            if (data.get("left_chakra") == dict(x_ratio=.10, y_ratio=.08, spacing=.025)
                    and data.get("right_chakra") == dict(x_ratio=.90, y_ratio=.08, spacing=.025)
                    and data.get("detection_mode", "adaptive") == "adaptive"
                    and not data.get("energy_bar_names")):
                for key in ("left_chakra", "right_chakra", "detection_mode", "energy_bar_names"):
                    data.pop(key, None)
            mode = data.get("detection_mode", "luminance")
            eb_offset = data.get("energy_bar_y_offset", 20)
            eb_names = data.get("energy_bar_names", Config().energy_bar_names)
            ocr_left = data.get("ocr_region_left", {"x_ratio": 0.02, "y_ratio": 0.13, "width_ratio": 0.10, "height_ratio": 0.04})
            ocr_right = data.get("ocr_region_right", {"x_ratio": 0.80, "y_ratio": 0.13, "width_ratio": 0.10, "height_ratio": 0.04})
            debug = data.get("debug_mode", False)

            if len(left) != 2 or len(right) != 2:
                return Config()
            if not isinstance(threshold, int):
                threshold = 128
            if not isinstance(sample_radius, int) or sample_radius < 0:
                sample_radius = 2
            if not isinstance(debounce, int) or debounce < 1:
                debounce = 4
            if not isinstance(trigger, int) or trigger < 1:
                trigger = 2
            if not isinstance(confirmation, int) or isinstance(confirmation, bool) or confirmation < 1:
                confirmation = 150
            if mode not in ("adaptive", "luminance", "chroma"):
                mode = "adaptive"
            if not isinstance(eb_names, list):
                eb_names = []
            if not isinstance(eb_offset, int):
                eb_offset = 20

            return Config(
                left_offset=left,
                right_offset=right,
                left_fullscreen_offset=left_full,
                right_fullscreen_offset=right_full,
                left_chakra=_parse_chakra(data, "left_chakra", ChakraSlot(0.11, 0.116, 0.016)),
                right_chakra=_parse_chakra(data, "right_chakra", ChakraSlot(0.842, 0.116, 0.016)),
                brightness_threshold=threshold,
                sample_radius=sample_radius,
                debounce_frames=debounce,
                trigger_frames=trigger,
                confirmation_ms=confirmation,
                detection_mode=mode,
                energy_bar_y_offset=eb_offset,
                energy_bar_names=eb_names,
                ocr_region_left=ocr_left,
                ocr_region_right=ocr_right,
                debug_mode=bool(debug),
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return Config()


def save_config(config: Config) -> None:
    try:
        data = {
            "left_offset": list(config.left_offset),
            "right_offset": list(config.right_offset),
            "left_fullscreen_offset": list(config.left_fullscreen_offset),
            "right_fullscreen_offset": list(config.right_fullscreen_offset),
            "left_chakra": {
                "x_ratio": config.left_chakra.x_ratio,
                "y_ratio": config.left_chakra.y_ratio,
                "spacing": config.left_chakra.spacing,
            },
            "right_chakra": {
                "x_ratio": config.right_chakra.x_ratio,
                "y_ratio": config.right_chakra.y_ratio,
                "spacing": config.right_chakra.spacing,
            },
            "brightness_threshold": config.brightness_threshold,
            "sample_radius": config.sample_radius,
            "debounce_frames": config.debounce_frames,
            "trigger_frames": config.trigger_frames,
            "confirmation_ms": config.confirmation_ms,
            "detection_mode": config.detection_mode,
            "energy_bar_y_offset": config.energy_bar_y_offset,
            "energy_bar_names": config.energy_bar_names,
            "ocr_region_left": config.ocr_region_left,
            "ocr_region_right": config.ocr_region_right,
            "debug_mode": config.debug_mode,
        }
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass
