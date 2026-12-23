"""Fixed R2 composition features and the full-data Case A release."""
from dataclasses import dataclass
from hashlib import sha256
from importlib import metadata
import json
import os
from pathlib import Path

from .features import composition_features
from .phase3 import LOG


def digest(path):
    with Path(path).open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream, "sha256").hexdigest()


class R2Features:
    def __init__(self, mapping, schema, solvent, anion):
        self.mapping = mapping
        self.schema = schema
        extra = [*next(iter(solvent.values())), *next(iter(anion.values()))]
        if len(schema) != 62 or schema != mapping["features"] + extra or len(set(schema)) != 62:
            raise ValueError("R2 composition feature order differs from the verified schema")
        for lookup, names, identities in ((solvent, extra[:14], mapping["solvents"]),
                                          (anion, extra[14:], mapping["anions"])):
            if set(lookup) != set(identities) or any(list(row) != names for row in lookup.values()):
                raise ValueError("Incomplete R2 descriptor lookup")
        self.solvent, self.anion = solvent, anion

    @classmethod
    def from_folder(cls, folder):
        def read(name):
            return json.loads((folder / name).read_text(encoding="utf-8"))
        return cls(read("mapping.json"), read("schema.json"), read("solvent.json"), read("anion.json"))

    def vector(self, cation, anion, solvent, molality):
        import numpy as np
        base = composition_features(self.mapping, cation, anion, solvent, molality)
        extra = [*self.solvent[solvent].values(), *self.anion[anion].values()]
        return np.column_stack((base, [extra]))


def raw_target(z):
    import numpy as np
    return np.maximum(10.0 ** np.clip(z, -12, 12) - 1e-6, 0.0)


def predict_raw(models, x):
    import numpy as np
    a, b = (np.log10(raw_target(est.predict(x)) + 1e-6) for est in models)
    return raw_target(0.5 * a + 0.5 * b)


def checked_files(folder, manifest_sha):
    folder = Path(folder).resolve(strict=True)
    manifest = folder / "manifest.json"
    if folder.is_relative_to(Path(__file__).resolve().parents[2] / "static"):
        raise ValueError("Model bundles belong outside static files")
    if not manifest_sha or manifest.is_symlink() or digest(manifest) != manifest_sha:
        raise ValueError("R2 manifest must match its pinned checksum")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    expected = {"mapping.json", "schema.json", "solvent.json", "anion.json", "case_a.joblib", "verification.json"}
    if set(meta["sha256"]) != expected or meta["fit_rows"] != 5595:
        raise ValueError("Expected the complete-data Case A R2 release")
    for name, hash_value in meta["sha256"].items():
        path = folder / name
        if path.is_symlink() or digest(path) != hash_value:
            raise ValueError(f"R2 artifact failed integrity verification: {name}")
    return folder, meta


@dataclass
class CaseA:
    features: R2Features | None = None
    estimators: tuple = ()
    version: str | None = None

    @classmethod
    def load(cls, folder, manifest_sha):
        import joblib
        folder, meta = checked_files(folder, manifest_sha)
        if any(metadata.version(n) != v for n, v in meta["dependencies"].items()):
            raise ValueError("Case A R2 dependency mismatch")
        features = R2Features.from_folder(folder)
        estimators = joblib.load(folder / "case_a.joblib")
        if len(estimators) != 2 or any(m.n_features_in_ != 62 for m in estimators):
            raise ValueError("Case A R2 estimator input shape mismatch")
        return cls(features, estimators, meta["release"])

    @classmethod
    def startup(cls):
        folder = os.environ.get("ATLAS_CASE_A_BUNDLE")
        if folder:
            try:
                return cls.load(folder, os.environ.get("ATLAS_CASE_A_MANIFEST_SHA256"))
            except Exception:
                LOG.exception("Case A R2 release unavailable")
        return cls()

    def predict(self, cation, anion, solvent, molality):
        return float(predict_raw(self.estimators, self.features.vector(cation, anion, solvent, molality))[0])
