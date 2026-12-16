"""Verify and serve the pinned Phase 3 CPU release."""
from dataclasses import dataclass
from hashlib import sha256
from importlib import metadata
import json
import logging
import math
import os
from pathlib import Path
import sys

from .features import composition_features, physical_features

LOG = logging.getLogger(__name__)
MANIFEST_SHA = "062b32acc151eec78b51c2bcb5faacf3444fa4c2d213a7b76838cf89e518ba30"


def verify(directory):
    folder = Path(directory).resolve(strict=True)
    if folder.is_relative_to(Path(__file__).resolve().parents[2] / "static"):
        raise ValueError("Private model bundle must be outside static/")
    manifest = folder / "manifest.json"
    if manifest.is_symlink() or sha256(manifest.read_bytes()).hexdigest() != MANIFEST_SHA:
        raise ValueError("Unrecognized Phase 3 release manifest")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for name, digest in data["sha256"].items():
        p = folder / name
        if Path(name).name != name or p.is_symlink() or sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError("CPU artifact integrity failure")
    return folder, data


def load_inference(folder, manifest):
    import joblib
    import numpy as np

    from .coordination import KEYS

    mapping = json.loads((folder / "mapping.json").read_text(encoding="utf-8"))
    predictors = {
        mode: joblib.load(folder / f"conductivity_{mode}.joblib")
        for mode in manifest["conductivity_modes"]
    }
    viscosity = joblib.load(folder / "viscosity.joblib")

    def infer_viscosity(cation, anion, solvent, molality):
        x = composition_features(mapping, cation, anion, solvent, molality)
        value = float(10 ** viscosity.predict(x)[0])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid viscosity result")
        return value

    def raw(z):
        return np.maximum(10.0 ** np.clip(z, -12, 12) - 1e-6, 0.0)

    def predict(mode, cation, anion, solvent, molality, *, viscosity_mpa_s=None,
                coordination=None, coordination_predict=None):
        x = composition_features(mapping, cation, anion, solvent, molality)
        if mode in ("D", "G"):
            if coordination_predict is None:
                raise ValueError("Coordination V1 required")
            result = coordination_predict(cation, anion, solvent, molality)
            coordination = tuple(result[key] for key in KEYS)
        if mode == "G":
            viscosity_mpa_s = infer_viscosity(cation, anion, solvent, molality)
        offset = 0.0
        if mode in ("C", "D", "G"):
            row, offset = physical_features(molality, viscosity_mpa_s, coordination)
            x = np.column_stack((x, [row]))
        hgb, svr = predictors[mode]
        hgb_log = np.log10(raw(hgb.predict(x) + offset) + 1e-6)
        svr_log = np.log10(raw(svr.predict(x)) + 1e-6)
        conductivity = float(raw(0.5 * hgb_log + 0.5 * svr_log)[0])
        if not math.isfinite(conductivity):
            raise ValueError("Nonfinite conductivity")
        return dict(conductivity_mS_cm=conductivity, viscosity_mpa_s=viscosity_mpa_s,
                    coordination=coordination)

    return infer_viscosity, predict


@dataclass
class CPURelease:
    viscosity: object = None
    predict: object = None
    version: str | None = None
    modes: tuple = ()
    state: str = "MODEL_NOT_LOADED"

    @classmethod
    def startup(cls):
        setting = os.environ.get("ATLAS_CPU_BUNDLE")
        if not setting:
            return cls()
        try:
            folder, meta = verify(setting)
            if sys.version_info[:2] != (3, 12):
                raise ValueError("CPU bundle requires Python 3.12")
            if any(metadata.version(n) != v for n,v in meta["dependencies"].items()):
                raise ValueError("CPU dependency version mismatch")
            viscosity, predict = load_inference(folder, meta)
            viscosity("Li","PF6","EC",1.0)
            predict("A","Li","PF6","EC",1.0)
            return cls(viscosity,predict,meta["release"],tuple(meta["conductivity_modes"]),"LOADED")
        except Exception:
            LOG.exception("CPU release unavailable")
            return cls(state="MODEL_UNAVAILABLE")

    def status(self, name):
        d={"model":name,"loaded":self.predict is not None,"status":self.state}
        if self.version:
            d["version"]=self.version
        if self.modes and name=="HGB-SVR":
            d["configurations"]=list(self.modes)
        return d
