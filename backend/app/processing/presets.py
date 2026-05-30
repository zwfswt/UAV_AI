from __future__ import annotations

QUALITY_PRESETS: dict[str, dict[str, float | int]] = {
    "low": {
        "openmvs_resolution_level": 2,
        "openmvs_number_views": 3,
        "dsm_resolution": 0.10,
        "dsm_radius": 0.30,
    },
    "medium": {
        "openmvs_resolution_level": 1,
        "openmvs_number_views": 5,
        "dsm_resolution": 0.05,
        "dsm_radius": 0.15,
    },
    "high": {
        "openmvs_resolution_level": 0,
        "openmvs_number_views": 7,
        "dsm_resolution": 0.02,
        "dsm_radius": 0.08,
    },
}


def quality_preset(name: str) -> dict[str, float | int]:
    return QUALITY_PRESETS.get(name.lower(), QUALITY_PRESETS["medium"])
