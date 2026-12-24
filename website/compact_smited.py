"""Derive a smaller private ONNX artifact and gate against all random-test predictions."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
import onnxruntime as ort
import pandas as pd
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

from app.adapters.case_a import R2Features, raw_target, digest
from app.adapters.smited_runtime import inputs_for

BLOCK = 64


def compact(source, features, archive, output):
    existing=json.loads((source/"verification.json").read_text(encoding="utf-8"))
    assert existing["random_test_rows"] == 560
    graph=onnx.load(source/"model.onnx")
    pool=max(graph.graph.initializer,key=lambda t:np.prod(t.dims))
    weight=numpy_helper.to_array(pool).astype(np.float32)
    if pool.data_type!=TensorProto.FLOAT16 or not pool.name.startswith("first.weight") or weight.shape!=(768,88320):
        raise ValueError(f"Unexpected pooling matrix shape or type: {pool.name} {weight.shape}")
    key=pool.name
    grouped=weight.reshape(weight.shape[0],-1,BLOCK)
    scale=np.max(np.abs(grouped),axis=-1,keepdims=True)/127.0
    scale=np.where(scale>0,scale,1.0).astype(np.float32)
    bins=np.rint(grouped/scale).clip(-127,127).astype(np.int8)
    graph.graph.initializer.remove(pool)
    graph.graph.initializer.extend([
        numpy_helper.from_array(bins,key+"__values"),
        numpy_helper.from_array(scale,key+"__scales"),
        numpy_helper.from_array(np.asarray(weight.shape,dtype=np.int64),key+"__shape"),
    ])
    prefix=[
        helper.make_node("Cast",[key+"__values"],[key+"__int8_cast"],to=TensorProto.FLOAT),
        helper.make_node("Mul",[key+"__int8_cast",key+"__scales"],[key+"__dequantized"]),
        helper.make_node("Reshape",[key+"__dequantized",key+"__shape"],[key+"__fp32"]),
    ]
    nodes=list(graph.graph.node)
    original=[n for n in nodes if list(n.input)==[key] and n.op_type=="Cast"]
    if len(original)!=1:
        raise ValueError("Pooling storage cast not uniquely identified")
    original[0].input[0]=key+"__fp32"
    graph.graph.ClearField("node")
    graph.graph.node.extend([*prefix,*nodes])
    output.mkdir(mode=0o700,parents=True,exist_ok=False)
    onnx.save(graph,output/"model.onnx")
    (output/"inputs.json").write_bytes((source/"inputs.json").read_bytes())
    del graph,weight,grouped,scale,bins

    opt=ort.SessionOptions()
    opt.intra_op_num_threads=2
    opt.inter_op_num_threads=1
    before=ort.InferenceSession(str(source/"model.onnx"),sess_options=opt,providers=["CPUExecutionProvider"])
    after=ort.InferenceSession(str(output/"model.onnx"),sess_options=opt,providers=["CPUExecutionProvider"])
    f=R2Features.from_folder(features)
    metadata=json.loads((source/"inputs.json").read_text(encoding="utf-8"))
    test=pd.read_csv(archive,float_precision="round_trip")
    if len(test)!=560:
        raise ValueError("Expected the full 560-row random test")
    earlier,smaller,times=[],[],[]
    for i,case in enumerate(test[["Cation","Anion","Solvent","Concentration (mol/kg)"]].itertuples(index=False,name=None)):
        row=inputs_for(metadata,f,*case)
        earlier.extend(before.run(None,row)[0])
        start=perf_counter()
        smaller.extend(after.run(None,row)[0])
        times.append(perf_counter()-start)
        if (i+1)%140==0:
            print(f"Verified predictions for {i+1} / 560 random-test formulations",flush=True)
    y=test["actual_mS_cm"].values
    candidate=raw_target(smaller)
    reference=raw_target(earlier)
    maximum_log=float(np.max(np.abs(np.subtract(smaller,earlier))))
    old_mae=mean_absolute_error(y,reference)
    new_mae=mean_absolute_error(y,candidate)
    if maximum_log>0.025 or abs(new_mae-old_mae)>0.035:
        raise ValueError(f"Compact export exceeded its drift gates: {maximum_log=} {old_mae=} {new_mae=}")
    existing.update(
        onnx=dict(n=len(y),raw_R2=r2_score(y,candidate),log_R2=r2_score(np.log10(y+1e-6),smaller),
                  MAE_mS_cm=new_mae,RMSE_mS_cm=root_mean_squared_error(y,candidate)),
        weight_storage="Pooling matrix blockwise INT8 storage, other large weights FP16; all inference FP32",
        compact_parent_sha256=digest(source/"model.onnx"),
        max_log_difference_vs_fp16_storage_export=maximum_log,
        mean_abs_raw_difference_vs_fp16_storage_export_mS_cm=float(np.mean(np.abs(candidate-reference))),
        max_abs_raw_difference_vs_fp16_storage_export_mS_cm=float(np.max(np.abs(candidate-reference))),
        onnx_bytes=(output/"model.onnx").stat().st_size,
        milliseconds_median=1000*float(np.median(times)),
    )
    (output/"verification.json").write_text(json.dumps(existing,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(existing),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("source","features","archive","output"):
        parser.add_argument("--"+key,type=Path,required=True)
    args=parser.parse_args()
    compact(args.source,args.features,args.archive,args.output)
