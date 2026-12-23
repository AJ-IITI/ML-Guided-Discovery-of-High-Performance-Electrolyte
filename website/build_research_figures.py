"""Prepare comparison-plot data for the authenticated Models page."""
import argparse
import json
from pathlib import Path

import pandas as pd

MODELS = ["HGB–SVR","SMI-TED"]
FORM = ["Cation","Anion","Solvent"]
CONC = "Concentration (mol/kg)"
Y = "actual_mS_cm"


def build(reference, output):
    def metrics(file):
        return [r for r in pd.read_csv(reference/file).to_dict("records")
                if r["scope"] in ("random","pooled") and r.get("model","HGB–SVR") in MODELS]
    result = {"matched": metrics("metrics.csv"), "phase4": metrics("phase4_refit_separate.csv"),
              "parity":{}, "solvents":{}, "curves":[]}
    for scope,file in (("random","random_predictions.csv"),("pooled","pooled_predictions.csv")):
        rows = pd.read_csv(reference/file).sort_values("ID")
        assert len(rows) == (560 if scope=="random" else 5595) and rows.ID.is_unique
        assert (rows[Y]>0).all() and rows[[Y,*MODELS]].notna().all().all()
        result["parity"][scope] = rows[[Y,*MODELS]].round(8).values.tolist()
        grouped = rows.assign(**{m:(rows[m]-rows[Y]).abs() for m in MODELS}).groupby("Solvent")
        result["solvents"][scope] = [{"solvent":code, "n":len(values),
                                     "mae":values[MODELS].mean().round(6).tolist()} for code,values in grouped]
        if scope == "pooled":
            pick = [("Li","PF6","EC"),("Li","PF6","DMC"),("Na","FSI","DMC"),("K","TFSI","AN"),
                    ("Li","TFSI","DMSO"),("Na","PF6","PC")]
            groups = rows.groupby(FORM)
            for c,a,s in pick:
                group = groups.get_group((c,a,s)).sort_values(CONC)
                result["curves"].append({"name":f"{c}/{a} in {s}", "fold":group.run.iloc[0],
                                         "points":group[[CONC,Y,*MODELS]].round(8).values.tolist()})
    output.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n",encoding="utf-8")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    build(args.reference,args.output)
