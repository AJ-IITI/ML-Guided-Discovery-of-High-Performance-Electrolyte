"""Replay the reserved test split, then export the separately refitted Case A."""
import argparse
from importlib import metadata
import json
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

from app.adapters.case_a import CaseA, R2Features, digest, predict_raw
from app.adapters.phase3 import verify

RELEASE = "oedb-case-a-r2-v1"


def fit(x, y):
    estimators = (HistGradientBoostingRegressor(max_iter=260, learning_rate=.05, max_leaf_nodes=15,
                  l2_regularization=5., min_samples_leaf=20, early_stopping=False, random_state=42),
                  SVR(C=3., gamma=.03, epsilon=.06))
    models = tuple(make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                                 StandardScaler(), estimator) for estimator in estimators)
    for model in models:
        model.fit(x, np.log10(y + 1e-6))
    return models


def report(actual, pred):
    return dict(raw_R2=r2_score(actual, pred), log_R2=r2_score(np.log10(actual+1e-6), np.log10(pred+1e-6)),
                MAE_mS_cm=mean_absolute_error(actual, pred), RMSE_mS_cm=root_mean_squared_error(actual, pred))


def build(materials, out):
    root = materials / "case_a"
    old, _ = verify(materials / "private" / "release")
    csv = lambda path: pd.read_csv(path, float_precision="round_trip", index_col=0)
    schema = json.loads((root/"r2_schema.json").read_text())
    features = R2Features(json.loads((old/"mapping.json").read_text()), schema,
                          csv(root/"r2_solvent_lookup.csv").to_dict("index"),
                          csv(root/"r2_anion_lookup.csv").to_dict("index"))
    x = csv(root/"R2_matrix.csv.gz").sort_index()
    labels = csv(root/"oedb_conductivity.csv").reindex(x.index)
    assert len(x) == len(labels) == 5616 and x.index.is_unique and labels.index.is_unique
    assert x.columns.tolist() == schema
    rebuilt = np.vstack([features.vector(*row) for row in labels.iloc[:, :4].itertuples(index=False, name=None)])
    np.testing.assert_allclose(rebuilt, x.values, rtol=1e-13, atol=1e-13, equal_nan=True)
    y = labels.iloc[:, -1]
    eligible = y.notna() & (y > 0)
    assert eligible.sum() == 5595
    roles = csv(root/"11_split_manifest.csv").reindex(x.index)["random_role"]
    train, test = (x.index[eligible & roles.eq(role)] for role in ("train", "test"))
    archived = csv(materials/"reference"/"random_predictions.csv")
    assert len(train) == 4475 and len(test) == 560 and set(test) == set(archived.index)
    replay = predict_raw(fit(x.loc[train].values, y.loc[train].values), x.loc[archived.index].values)
    drift = float(np.max(np.abs(replay - archived["HGB–SVR"])))
    local_reference = csv(materials/"reference"/"replay.csv").reindex(archived.index).iloc[:, 0]
    np.testing.assert_allclose(replay, local_reference, rtol=1e-9, atol=1e-9)
    checks = dict(feature_rows=len(x), feature_columns=len(schema),
                  maximum_feature_difference=float(np.nanmax(np.abs(rebuilt-x.values))), train_rows=len(train),
                  test_rows=len(test), archived=report(archived["actual_mS_cm"], archived["HGB–SVR"]),
                  replay=report(y.loc[archived.index], replay), maximum_archived_prediction_difference_mS_cm=drift)
    print(json.dumps(checks), flush=True)
    release = fit(x.loc[eligible].values, y.loc[eligible].values)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    def dump(name, value):
        (out/name).write_text(json.dumps(value, indent=2)+"\n", encoding="utf-8")
    shutil.copyfile(old/"mapping.json", out/"mapping.json")
    for name, value in (("schema.json", schema), ("solvent.json", features.solvent), ("anion.json", features.anion)):
        dump(name, value)
    joblib.dump(release, out/"case_a.joblib", compress=3)
    examples = [("Li","PF6","EC",1.), ("Li","PF6","EC",1.25), ("Na","FSI","DMC",2.37), ("K","TFSI","AN",3.64)]
    checks["examples"] = [{"inputs": args, "conductivity_mS_cm": float(predict_raw(release, features.vector(*args))[0])}
                          for args in examples]
    dump("verification.json", checks)
    deps = {n:metadata.version(n) for n in ("numpy","scipy","scikit-learn","joblib")}
    dump("manifest.json", dict(release=RELEASE, fit_rows=int(eligible.sum()), dependencies=deps,
        fit="all positive labelled OEDB rows after independent train-only replay",
        source_matrix_sha256=digest(root/"R2_matrix.csv.gz"),
        sha256={p.name:digest(p) for p in sorted(out.iterdir())}))
    reloaded = CaseA.load(out, digest(out/"manifest.json"))
    for e in checks["examples"]:
        np.testing.assert_allclose(reloaded.predict(*e["inputs"]), e["conductivity_mS_cm"], rtol=1e-12, atol=1e-12)
    print("Release and reload passed", digest(out/"manifest.json"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.materials, args.output)
