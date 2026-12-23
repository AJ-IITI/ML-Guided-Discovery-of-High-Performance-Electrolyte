"""Stage the private ONNX inference API and its checksum-pinned model."""
import argparse
import json
from pathlib import Path
from shutil import copy2

from app.adapters.case_a import digest
from app.adapters.smited import CHECKPOINT


def stage(export, features, output, split=False):
    root = Path(__file__).resolve().parent
    output = output.resolve()
    if output.exists() or output.is_relative_to(root.parent):
        raise ValueError("Use a fresh private directory outside the repository")
    checks = json.loads((export/"verification.json").read_text(encoding="utf-8"))
    if checks.get("checkpoint_sha256") != CHECKPOINT or checks.get("random_test_rows") != 560 or "onnx" not in checks:
        raise ValueError("SMI-TED export lacks its complete offline audit")
    output.mkdir(mode=0o700,parents=True)
    for src in (root/"deploy/smited").iterdir():
        if src.is_file():
            copy2(src,output/src.name)
    package = output/"website/app/adapters"
    package.mkdir(parents=True)
    for name in ("__init__.py","case_a.py","features.py","phase3.py","smited.py","smited_runtime.py"):
        copy2(root/"app/adapters"/name,package/name)
    private = output/"private-smited"
    desc = private/"features"
    desc.mkdir(parents=True)
    sha = {}
    for src, dst in [(export, private),(features,desc)]:
        names = ("inputs.json","verification.json") if src == export else ("mapping.json","schema.json","solvent.json","anion.json")
        for name in names:
            target = dst/name
            copy2(src/name,target)
            sha[target.relative_to(private).as_posix()]=digest(target)
    model=export/"model.onnx"
    sha["model.onnx"]=digest(model)
    if split:
        with model.open("rb") as source:
            for i,part in enumerate(iter(lambda:source.read(9*1024*1024),b"")):
                (private/f"model.onnx.part{i:02d}").write_bytes(part)
    else:
        copy2(model,private/"model.onnx")
    meta = private/"manifest.json"
    meta.write_text(json.dumps(dict(checkpoint=CHECKPOINT,onnxruntime="1.32.0",sha256=sha),indent=2)+"\n",encoding="utf-8")
    (private/"pin.sha256").write_text(digest(meta)+"\n",encoding="ascii")
    return output


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("export","features","output"):
        p.add_argument("--"+key,type=Path,required=True)
    p.add_argument("--split",action="store_true")
    a=p.parse_args()
    print(stage(a.export,a.features,a.output,a.split))
