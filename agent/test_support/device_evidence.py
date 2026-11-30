"""Optional local game evidence. Real screenshots are never repository fixtures."""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest


EVIDENCE_DIR = Path(__file__).resolve().parents[2] / "debug/test-fixtures"


@pytest.fixture(autouse=True)
def require_device_evidence():
    if not EVIDENCE_DIR.is_dir() or not any(EVIDENCE_DIR.glob("*.png")):
        pytest.skip("Real-frame replay requires ignored local evidence in debug/test-fixtures")


def evidence_path(*parts: str) -> Path:
    """Resolve an optional ignored local crop, skipping only its replay."""
    path = EVIDENCE_DIR.joinpath(*parts)
    if not path.is_file():
        pytest.skip("Real-frame replay requires ignored local evidence in debug/test-fixtures")
    return path


def paste_evidence_crop(frame: np.ndarray, manifest: Path, legacy_file: str) -> None:
    """Replay a legacy crop when available, or use the pinned refresh in the same fixture group."""
    record = json.loads(manifest.read_text(encoding="utf-8"))
    legacy = EVIDENCE_DIR / legacy_file
    if legacy.is_file():
        crop = cv2.imread(str(legacy))
    else:
        raw = evidence_path(manifest.parent.name, record["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == record["sha256"]
        crop = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        assert crop is not None and hashlib.sha256(crop.tobytes()).hexdigest() == record["bgr_sha256"]
    x, y, width, height = record["roi"]
    assert crop is not None and crop.shape == (height, width, 3)
    frame[y:y + height, x:x + width] = crop
