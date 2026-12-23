"""Restore the audited SMI-TED checkpoint and export a private CPU inference graph."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from app.adapters.case_a import R2Features, digest

BASE = "baf252dbc081a00c68d2fd6ed8b08a0db0fa15244cfea442d49f0619a3a65375"
BEST = "65386d39b5b1ac146980901c78674efeba58ca6f6c4634963ce482c0844bea3f"
SOURCE = "6fa9b00d0d50759ae31592b4428276e02767f7dbc58af1888aa12da08505e5d4"
VOCAB = "8576b60e838336837f9e894457ef144f440c4d31bc8ceda2315fb5b28a6dfd95"


def build(args):
    import numpy as np
    import pandas as pd
    import torch
    from rdkit import Chem

    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    for path, expected in ((args.base, BASE), (args.run/"best.pt", BEST),
                           (args.training/"vendor/official_load.py", SOURCE),
                           (args.training/"vendor/bert_vocab_curated.txt", VOCAB)):
        if digest(path) != expected:
            raise ValueError(f"Unexpected checkpoint, source or vocabulary: {path.name}")
    sys.path.insert(0, str(args.training.resolve()))
    from src.checkpoint import load_model_state
    from src.data import OEDBData, canonical_formulations, collate, tokenize_checked
    from src.metrics import metrics, raw_target
    from src.model import FusionModel, official_module, tokenizer

    start = perf_counter()
    best = torch.load(args.run/"best.pt", map_location="cpu", weights_only=False, mmap=True)
    identity = best["identity"]
    assert identity["model_metadata"]["checkpoint_sha256"] == BASE
    assert identity["config"]["feature_case"] == "A_R2" and identity["config"]["model"]["upper_layers"] == 2
    manifest = json.loads((args.run/"run_identity.json").read_text())
    assert json.loads(json.dumps(identity)) == manifest
    pre = best["preprocess"]
    assert pre.fit_rows == 4475 and len(pre.names) == 62
    features = R2Features.from_folder(args.case_a)
    assert features.schema == pre.names
    generic = torch.load(args.base, map_location="cpu", weights_only=False, mmap=True)
    tokenizer_model = tokenizer()
    model = FusionModel(official_module(), generic["hparams"], generic["MODEL_STATE"], identity["config"], tokenizer_model)
    load_model_state(model, best["weights"], best["mutable"])
    model.set_training(False)
    del generic
    print(f"Restored pinned SMI-TED checkpoints in {perf_counter()-start:.2f}s", flush=True)

    data = OEDBData(args.training/"inputs", {"kind":"random"}, "A_R2")
    assert identity["feature_schema_sha256"] == data.schema_hash and identity["feature_inputs_sha256"] == data.feature_inputs_hash
    assert identity["data_sha256"] == data.data_hash and identity["split_sha256"] == data.split_hash
    texts, _, salts = canonical_formulations(data)
    saved_salts = pd.read_csv(args.run/"verified_salt_smiles.csv")
    assert salts.equals(saved_salts)
    tokens = tokenize_checked(texts, tokenizer_model, model.max_len)
    xs = np.vstack([features.vector(*row) for row in data.d.iloc[:,[
        data.d.columns.get_loc(c) for c in ("Cation","Anion","Solvent","Concentration (mol/kg)")
    ]].itertuples(index=False, name=None)])
    np.testing.assert_allclose(xs, data.x.values, atol=1e-13, rtol=1e-13, equal_nan=True)
    numeric = pre.transform(data.x)
    ix = data.ix["test"]
    archived = pd.read_csv(args.run/"test_predictions.csv", float_precision="round_trip").set_index("ID").loc[data.d.iloc[ix].ID]
    actual, expected = archived.actual_mS_cm.values, archived.predicted_log10.values
    scans = {}
    if args.cpu_verification:
        saved=json.loads(args.cpu_verification.read_text())
        if saved["checkpoint_sha256"]!=BEST or saved["base_sha256"]!=BASE or saved["random_test_rows"]!=len(ix):
            raise ValueError("CPU audit is for a different checkpoint or test split")
        scans=saved["cpu_precision"]
    samples = list(range(0, len(ix), 8))
    for precision in (() if scans else ("fp32", "bf16")):
        start = perf_counter()
        predictions = []
        with torch.inference_mode(), torch.autocast("cpu", dtype=torch.bfloat16, enabled=precision=="bf16"):
            for offset in samples:
                batch = ix[offset:offset+8]
                ids, mask, x, _ = collate(batch, tokens, numeric, None, tokenizer_model.pad_token_id, torch.device("cpu"))
                predictions.extend(model(ids, mask, x).numpy())
        z = np.asarray(predictions, dtype=np.float64)
        raw_delta = np.abs(raw_target(z) - archived.predicted_mS_cm.values)
        scans[precision] = dict(metrics(actual,z), mean_abs_log_difference=float(np.mean(np.abs(z-expected))),
                         max_abs_log_difference=float(np.max(np.abs(z-expected))),
                         max_abs_raw_difference_mS_cm=float(raw_delta.max()),
                         mean_abs_raw_difference_mS_cm=float(raw_delta.mean()), seconds=perf_counter()-start)
        print(precision, json.dumps(scans[precision]), flush=True)
    args.out.mkdir(parents=True, exist_ok=False, mode=0o700)
    def dump(name, values):
        (args.out/name).write_text(json.dumps(values, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    dump("verification.json", dict(checkpoint_sha256=BEST, base_sha256=BASE, fit_rows=pre.fit_rows,
                                   random_test_rows=len(ix), cpu_precision=scans))
    if not args.export:
        return

    # Every mole percentage is six-decimal positive text. Each numeric digit
    # and punctuation symbol is one token. Two 2-digit integer parts bound
    # every catalogue formulation, including unsampled concentrations.
    salt_lookup = {f"{c}/{a}": s for c,a,s in salts[["Cation","Anion","salt_canonical_smiles"]].itertuples(index=False,name=None)}
    solvent_lookup = {s:Chem.MolToSmiles(Chem.MolFromSmiles(sm),canonical=True)
                      for s,sm in data.d[["Solvent","Solvent SMILES"]].drop_duplicates().itertuples(index=False,name=None)}
    from itertools import product
    masses = [v["descriptors"][0] for v in features.mapping["entries"]["solvent"].values()]
    assert 100*4/(4+1000/max(masses)) < 99.999999
    assert 100*(1-0.5/(0.5+1000/min(masses))) < 99.999999
    bound_text = ["<eos>".join((s,"99.000000",v,"99.000000",*(["O","0.0"]*4)))
                  for s,v in product(salt_lookup.values(),solvent_lookup.values())]
    width = max(map(len, tokenize_checked(bound_text, tokenizer_model, model.max_len)))
    print(f"Bounded catalog token window: {width} of {model.max_len}",flush=True)
    assert width < model.max_len and int(max(map(len,tokens))) <= width
    assert np.array_equal(pre.scaler.mean_.shape, (62,))
    assert len(pre.imputer.indicator_.features_) == 0
    pattern = tokenizer_model.regex_tokenizer.pattern
    from app.adapters.smited_runtime import encode, inputs_for
    bundle = dict(salts=salt_lookup, solvents=solvent_lookup, tokens=tokenizer_model.get_vocab(),
                  pattern=pattern, width=width, pad=tokenizer_model.pad_token_id, bos=tokenizer_model.cls_token_id,
                  eos=tokenizer_model.sep_token_id, median=pre.imputer.statistics_.tolist(),
                  mean=pre.scaler.mean_.tolist(), scale=pre.scaler.scale_.tolist())
    assert all(np.array_equal(encode(t,bundle), ids) for t,ids in zip(texts,tokens))
    # The official encoder zeros padded token positions. Restrict the first
    # pool matrix to the verified window; omitted columns multiply exact zero.
    import torch.nn.functional as F
    from fast_transformers.masking import FullMask, LengthMask
    class FixedWindow(torch.nn.Module):
        def __init__(self, original):
            super().__init__()
            self.original = original
            self.attention = FullMask(width,device=torch.device("cpu"))
            fc = original.pool.fc1
            self.first = torch.nn.Linear(width*original.n_embd, original.n_embd)
            with torch.no_grad():
                self.first.weight.copy_(fc.weight[:,:width*original.n_embd])
                self.first.bias.copy_(fc.bias)
        def forward(self, ids, mask, numeric_features):
            original = self.original
            encoder = original.encoder
            keys = LengthMask(mask.sum(-1), max_len=width)
            tokens = encoder.blocks(encoder.tok_emb(ids), attn_mask=self.attention, length_mask=keys)
            tokens = tokens * mask.unsqueeze(-1)
            hidden = self.first(tokens.reshape(tokens.shape[0], -1))
            molecular = original.molecular_norm(original.pool.lat(original.pool.ln_f(F.gelu(hidden))))
            auxiliary = original.numeric(numeric_features)
            return original.head(torch.cat((molecular, auxiliary), dim=-1)).squeeze(-1).float()

    trimmed = FixedWindow(model).eval()
    ex = inputs_for(bundle, features, "Li","PF6","EC",1.0)
    sample = tuple(torch.from_numpy(ex[k]) for k in ("ids","mask","numeric_features"))
    with torch.inference_mode():
        np.testing.assert_allclose(trimmed(*sample).numpy(), model(*sample).numpy(), rtol=1e-5,atol=1e-5)
        torch.onnx.export(trimmed, sample, str(args.out/"model.onnx"), input_names=list(ex),
                          output_names=["log_conductivity"], opset_version=17, dynamo=False,
                          do_constant_folding=True)
    dump("inputs.json", bundle)

    # Preserve the original checkpoints. Encode large ONNX constants as FP16
    # and cast before computation, then quantify the export drift on all 560 rows.
    import onnx
    from onnx import helper, numpy_helper, TensorProto
    graph = onnx.load(args.out/"model.onnx")
    decode = []
    for i, init in enumerate(graph.graph.initializer):
        if init.data_type != TensorProto.FLOAT or np.prod(init.dims) < 100000:
            continue
        original_name = init.name
        storage_name = original_name + "__storage_fp16"
        storage = numpy_helper.to_array(init).astype(np.float16)
        if not np.isfinite(storage).all():
            raise ValueError(f"FP16 export overflow for {original_name}")
        graph.graph.initializer[i].CopyFrom(numpy_helper.from_array(storage, storage_name))
        decode.append(helper.make_node("Cast", [storage_name], [original_name], to=TensorProto.FLOAT))
    nodes = list(graph.graph.node)
    graph.graph.ClearField("node")
    graph.graph.node.extend([*decode,*nodes])
    onnx.save(graph,args.out/"model.onnx")
    del graph,nodes,decode
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = args.threads
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(args.out/"model.onnx"), sess_options=options, providers=["CPUExecutionProvider"])
    served, baseline = [], []
    latencies = []
    for i in ix:
        r = data.d.iloc[i]
        row = inputs_for(bundle,features,r.Cation,r.Anion,r.Solvent,r["Concentration (mol/kg)"])
        assert np.array_equal(row["ids"][0,:len(tokens[i])],tokens[i])
        np.testing.assert_allclose(row["numeric_features"],numeric[i:i+1],rtol=1e-6,atol=1e-6)
        sample = tuple(torch.from_numpy(row[k]) for k in ("ids","mask","numeric_features"))
        with torch.inference_mode():
            baseline.extend(model(*sample).numpy())
        start = perf_counter()
        served.extend(session.run(None,row)[0])
        latencies.append(perf_counter()-start)
    np.testing.assert_allclose(served, baseline, rtol=0,atol=0.005)
    output = dict(checkpoint_sha256=BEST, base_sha256=BASE, fit_rows=pre.fit_rows, random_test_rows=len(ix),
                  cpu_precision=scans, onnx=metrics(actual, served), window=width,
                  max_onnx_log_difference_vs_fp32=float(np.max(np.abs(np.subtract(served,baseline)))),
                  mean_onnx_log_difference_vs_fp32=float(np.mean(np.abs(np.subtract(served,baseline)))) ,
                  maximum_onnx_raw_difference_vs_fp32_mS_cm=float(np.max(np.abs(raw_target(served)-raw_target(baseline)))),
                  weight_storage="FP16 for large tensors; cast to FP32 for inference",
                  onnx_bytes=(args.out/"model.onnx").stat().st_size,
                  milliseconds_median=1000*float(np.median(latencies)))
    dump("verification.json",output)
    print(json.dumps(output),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("training","base","run","case-a","out"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--export",action="store_true")
    p.add_argument("--cpu-verification",type=Path)
    p.add_argument("--threads",type=int,default=2)
    build(p.parse_args())
