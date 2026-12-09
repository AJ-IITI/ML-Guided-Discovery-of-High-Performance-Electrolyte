import json
import os
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.adapters.phase3 import CPURelease

AUTH=("atlas-test","ephemeral-test-only")
FORM={"cation":"Li","anion":"PF6","solvent":"EC","concentration_mol_kg":1.0}

def module(f,name):
    s=spec_from_file_location(name,f)
    a=module_from_spec(s)
    s.loader.exec_module(a)
    return a

def variables(cpu,coord):
    return patch.dict(os.environ,dict(ATLAS_CPU_BUNDLE=str(cpu),COORDINATION_BUNDLE=str(coord),
            ATLAS_PREVIEW_USER=AUTH[0],ATLAS_PREVIEW_PASSWORD=AUTH[1]))


class Phase3(TestCase):
    def test_absent_cpu_fails_closed(self):
        with TemporaryDirectory() as p,variables(p,""),TestClient(app) as c:
            self.assertEqual(c.get('/api/models/status').status_code,401)
            self.assertEqual(c.post('/api/viscosity',json=FORM,auth=AUTH).status_code,503)
            self.assertEqual(c.get('/healthz').status_code,200)
            self.assertEqual(c.post('/api/predict',json=FORM|dict(coordination_mode='composition'),auth=AUTH).status_code,503)

    @skipUnless(os.environ.get("TEST_CPU_BUNDLE") and os.environ.get("TEST_COORDINATION_BUNDLE"),"Pinned private bundles not configured")
    def test_modes_match_verified_cpu_inference(self):
        b=Path(os.environ["TEST_CPU_BUNDLE"]);q=Path(os.environ["TEST_COORDINATION_BUNDLE"])
        viscosity,predict=module(b/'inference.py','cpu_golden').load(b)
        cn=module(q/'predict.py','cn_golden').load_predictor(q)
        vals=tuple(FORM.values())
        start=CPURelease.startup
        with variables(b,q),patch.object(CPURelease,'startup',wraps=start) as loader,TestClient(app) as c:
            self.assertEqual(c.post('/api/viscosity',json=FORM).status_code,401)
            self.assertAlmostEqual(c.post('/api/viscosity',json=FORM,auth=AUTH).json()["viscosity_mpa_s"],viscosity(*vals),places=12)
            for key,ui,patch_inputs,ref_inputs in [
                ('A','composition',{},{}),
                ('C','manual',dict(viscosity_mpa_s=4.,coordination_cation_anion=1.,coordination_cation_solvent=4.),dict(viscosity_mpa_s=4.,coordination=(1.,4.))),
                ('D','automatic',dict(viscosity_mpa_s=4.),dict(viscosity_mpa_s=4.,coordination_predict=cn)),
            ]:
                r=c.post('/api/predict',json=FORM|patch_inputs|{"coordination_mode":ui},auth=AUTH)
                self.assertEqual(r.status_code,200,r.text)
                d=r.json()['predictions']
                self.assertEqual(d['hgb_svr']['configuration'],key)
                self.assertAlmostEqual(d['hgb_svr']['conductivity_mS_cm'],predict(key,*vals,**ref_inputs)['conductivity_mS_cm'],places=12)
                self.assertIsNone(d['hgb_svr']['interval_mS_cm'])
                self.assertIsNone(d['smited']['conductivity_mS_cm'])
            self.assertEqual(c.post('/api/predict',json=FORM|{"coordination_mode":"composition","viscosity_mpa_s":3.},auth=AUTH).status_code,422)
            self.assertEqual(c.post('/api/viscosity',json=FORM|{"concentration_mol_kg":.75},auth=AUTH).status_code,422)
            self.assertEqual(c.post('/api/viscosity',json=FORM|{"solvent":"BadSolvent"},auth=AUTH).status_code,422)
            self.assertEqual(c.get('/static/inference.py',auth=AUTH).status_code,404)
            self.assertEqual(loader.call_count,1)
