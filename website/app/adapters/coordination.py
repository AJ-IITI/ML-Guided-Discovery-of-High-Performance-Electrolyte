"""Load the approved Coordination V1 once per FastAPI process."""
from dataclasses import dataclass
from hashlib import sha256
from importlib import metadata
import json
import logging
import math
import os
from pathlib import Path
import sys
from typing import Callable

from .features import composition_features

LOG = logging.getLogger(__name__)
KEYS = ("cation_anion_coordination", "cation_solvent_coordination")
VERSION = "oedb-cn-2026-12-09-v1"
DIGESTS = {
    "predict.py": "fdc59e4eed17946171fc1282f119a707a1d0a0026ca1a723ff45c6b90de8b5fb",
    "metadata.json": "d0531e05087a16b1beb8c0f532a42f179b93750b56cc92c71bd030460a37af04",
    "mapping.json": "4f533f8a2f191749240aea0ad14d027fba9cb4d9e2d5b88d9604fbe718bed33f",
    "ca.joblib": "5093e4a5b32de49e63165257dc5a500164a5932074c1f8836624b1317521f41b",
    "cs.joblib": "e8f92e11f40c8d7c5b3bda3f0e3d7513882f819aa2cab49fe25f86986e623719",
}
DEPENDENCIES = {"scikit-learn": "1.8.0", "numpy": "2.3.5", "scipy": "1.17.0", "joblib": "1.5.3"}


def load_inference(folder):
    import joblib

    mapping = json.loads((folder / "mapping.json").read_text(encoding="utf-8"))
    estimators = [joblib.load(folder / name) for name in ("ca.joblib", "cs.joblib")]

    def predict(cation, anion, solvent, molality):
        x = composition_features(mapping, cation, anion, solvent, molality)
        return {key: float(model.predict(x)[0]) for key, model in zip(KEYS, estimators)}

    return predict


@dataclass(frozen=True)
class CoordinationPredictor:
    fn: Callable | None = None
    state: str = "MODEL_NOT_LOADED"

    @classmethod
    def startup(cls):
        setting = os.environ.get("COORDINATION_BUNDLE", "").strip()
        if not setting:
            return cls()
        try:
            directory = Path(setting).resolve(strict=True)
            static = Path(__file__).resolve().parents[2] / "static"
            if directory.is_relative_to(static):
                raise ValueError("The model directory must be outside static/")
            if sys.version_info[:2] != (3, 12):
                raise ValueError("Coordination V1 requires Python 3.12")
            for name, expected in DEPENDENCIES.items():
                if metadata.version(name) != expected:
                    raise ValueError(f"Incompatible version of {name}; expected {expected}")
            for name, digest in DIGESTS.items():
                source = directory / name
                if source.is_symlink() or not source.is_file() or sha256(source.read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Bundle integrity check failed for {name}")
            predict = load_inference(directory)
            example = predict("Li", "PF6", "EC", 1.0)
            if not all(math.isfinite(example[k]) and example[k] > 0 for k in KEYS):
                raise ValueError("Coordination smoke test failed")
            return cls(predict, "LOADED")
        except Exception:
            LOG.exception("Could not load the configured Coordination V1 bundle")
            return cls(state="MODEL_UNAVAILABLE")

    def status(self):
        return {
            "model": "Coordination V1", "status": self.state, "loaded": self.fn is not None,
            "version": VERSION if self.fn is not None else None,
            "fit_scope": "Refitted on all 5,616 OEDB rows after holdout evaluation." if self.fn else None,
        }

    def predict(self, form):
        result = {**self.status(), "source": None, **dict.fromkeys(KEYS)}
        if self.fn is None:
            return result
        try:
            values = self.fn(form.cation, form.anion, form.solvent, form.concentration_mol_kg)
            pair = {key: float(values[key]) for key in KEYS}
            if not all(math.isfinite(v) and v > 0 for v in pair.values()):
                raise ValueError("Invalid coordination output")
            return {**result, **pair, "source": "model"}
        except Exception:
            LOG.exception("Coordination inference failed")
            return {**result, "status": "INFERENCE_UNAVAILABLE"}
