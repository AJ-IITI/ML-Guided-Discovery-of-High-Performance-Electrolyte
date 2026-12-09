"""Exercise the API with the unmodified private V1 bundle."""
from importlib.util import spec_from_file_location, module_from_spec
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.adapters.coordination import CoordinationPredictor, DIGESTS, KEYS
from app.main import app

EXAMPLE = {"cation": "Li", "anion": "PF6", "solvent": "EC", "concentration_mol_kg": 1.0}
AUTH = ("atlas-test", "ephemeral-test-only")


class Coordination(TestCase):
    def config(self, path):
        return patch.dict(environ, {
            "COORDINATION_BUNDLE": str(path),
            "ATLAS_PREVIEW_USER": AUTH[0],
            "ATLAS_PREVIEW_PASSWORD": AUTH[1],
        })

    def test_empty_bundle_unavailable(self):
        with TemporaryDirectory() as p, self.config(p), TestClient(app) as client:
            self.assertEqual(client.get("/healthz").status_code, 200)
            self.assertEqual(client.get("/api/models/status").status_code, 401)
            r = client.post("/api/coordination", json=EXAMPLE, auth=AUTH)
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["status"], "MODEL_UNAVAILABLE")
            self.assertTrue(all(r.json()[k] is None for k in KEYS))

    @skipUnless(environ.get("TEST_COORDINATION_BUNDLE"), "Private golden bundle not configured")
    def test_golden_bundle_parity_and_once_per_lifespan(self):
        bundle = Path(environ["TEST_COORDINATION_BUNDLE"])
        spec = spec_from_file_location("coordination_reference", bundle/"predict.py")
        mod = module_from_spec(spec)
        spec.loader.exec_module(mod)
        standalone = mod.load_predictor(bundle)
        count = CoordinationPredictor.startup
        with self.config(bundle), patch.object(CoordinationPredictor, "startup", wraps=count) as loader, TestClient(app) as client:
            self.assertEqual(client.get("/predict").status_code, 401)
            self.assertEqual(client.get("/static/styles.css").status_code, 401)
            self.assertEqual(client.get("/static/ca.joblib", auth=AUTH).status_code, 404)
            self.assertEqual(client.get("/api/models/status", auth=AUTH).json()["coordination"]["status"], "LOADED")
            for c,a,s,m in [("Li","PF6","EC",1.),("Na","DFOB","TMP",.5),("K","ClO4","PC",4.)]:
                form = dict(zip(EXAMPLE, (c,a,s,m)))
                reply = client.post("/api/coordination", json=form, auth=AUTH)
                self.assertEqual(reply.status_code, 200, reply.text)
                body = reply.json()
                self.assertEqual(body["version"], mod.json.loads((bundle/"metadata.json").read_text())["version"])
                expected = standalone(c,a,s,m)
                for k in KEYS:
                    self.assertAlmostEqual(body[k], expected[k], places=12)
                self.assertFalse(body["domain"]["unseen_solvents_validated"])
            for update in [{"cation":"Mg"}, {"anion":"bad"}, {"solvent":"bad"}, {"concentration_mol_kg":.75}, {"viscosity_mpa_s":1.1}]:
                self.assertEqual(client.post("/api/coordination",json=EXAMPLE|update,auth=AUTH).status_code,422)
            r = client.post("/api/predict", json=EXAMPLE|{"viscosity_mpa_s":1.2}, auth=AUTH)
            self.assertEqual(r.status_code,200)
            b=r.json()
            self.assertEqual(b["coordination"]["source"],"model")
            self.assertTrue(all(m["conductivity_mS_cm"] is None for m in b["predictions"].values()))
            r=client.post("/api/predict",json=EXAMPLE|{"viscosity_mpa_s":1.2,"coordination_mode":"manual","coordination_cation_anion":2,"coordination_cation_solvent":4},auth=AUTH)
            self.assertEqual(r.json()["coordination"]["source"],"manual")
            self.assertEqual(r.json()["coordination"]["cation_solvent_coordination"],4)
            self.assertEqual(loader.call_count,1)

    @skipUnless(environ.get("TEST_COORDINATION_BUNDLE"), "Private golden bundle not configured")
    def test_corruption_rejected_before_loading(self):
        from shutil import copyfile
        bundle=Path(environ["TEST_COORDINATION_BUNDLE"])
        with TemporaryDirectory() as temp:
            p=Path(temp)
            for name in DIGESTS:
                if name != "cs.joblib":
                    copyfile(bundle/name,p/name)
            (p/"cs.joblib").write_bytes(b"corrupted")
            with self.config(temp), patch("app.adapters.coordination.util.spec_from_file_location") as importer, TestClient(app) as client:
                r=client.post("/api/coordination",json=EXAMPLE,auth=AUTH)
                self.assertEqual(r.json()["status"],"MODEL_UNAVAILABLE")
                importer.assert_not_called()
