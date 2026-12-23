import json
import os
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.adapters.case_a import CaseA, digest
from app.main import app


class CaseAR2Tests(TestCase):
    @skipUnless(os.environ.get("TEST_CASE_A_BUNDLE"), "Private R2 release required")
    def test_export_examples_and_reference_matching(self):
        path = Path(os.environ["TEST_CASE_A_BUNDLE"])
        pin = digest(path/"manifest.json")
        local = CaseA.load(path, pin)
        options = {"ATLAS_CASE_A_BUNDLE": str(path),"ATLAS_CASE_A_MANIFEST_SHA256":pin,
                   "ATLAS_PREVIEW_USER":"tester","ATLAS_PREVIEW_PASSWORD":"local-case-a-test"}
        auth = (options["ATLAS_PREVIEW_USER"],options["ATLAS_PREVIEW_PASSWORD"])
        fixtures = json.loads((path/"verification.json").read_text())["examples"]
        with patch.dict(os.environ, options), TestClient(app) as client:
            self.assertEqual(client.get("/api/models/status").status_code,401)
            for case in fixtures:
                c,a,s,m = case["inputs"]
                payload = dict(cation=c,anion=a,solvent=s,concentration_mol_kg=m,
                               coordination_mode="composition",models=["hgb_svr"])
                response = client.post("/api/predict",json=payload,auth=auth)
                self.assertEqual(response.status_code,200,response.text)
                data = response.json()
                model = data["predictions"]["hgb_svr"]
                self.assertEqual(model["descriptors"],62)
                self.assertAlmostEqual(model["conductivity_mS_cm"],local.predict(c,a,s,m),12)
                self.assertAlmostEqual(model["conductivity_mS_cm"],case["conductivity_mS_cm"],12)
                self.assertEqual(data["intermediate_molality"],m not in (0.5,1,1.5,2,2.5,3,3.5,4))
                self.assertEqual(data["oedb_reference"] is None,data["intermediate_molality"])
                if not data["intermediate_molality"]:
                    self.assertEqual(data["oedb_reference"]["source"],"OEDB molecular dynamics")
            self.assertEqual(client.post("/api/predict",json=payload|{"concentration_mol_kg":4.1},auth=auth).status_code,422)
            self.assertEqual(client.post("/api/predict",json=payload|{"coordination_mode":"hierarchical"},auth=auth).status_code,422)
