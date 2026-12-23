"""Package the site and pinned models for a private deployment upload."""
import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns

from app.adapters.coordination import DIGESTS
from app.adapters.phase3 import verify
from app.adapters.case_a import checked_files, digest


def build(bundle, output, cpu_bundle=None, platform="railway", case_a=None, research=None):
    root = Path(__file__).resolve().parents[1]
    bundle, output = bundle.resolve(), output.resolve()
    if output.is_relative_to(root) or output.exists():
        raise ValueError("Output must be a new directory outside the Git checkout")
    for filename, expected in DIGESTS.items():
        source = bundle / filename
        if not source.is_file() or source.is_symlink() or sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Original Coordination V1 checksum mismatch: {filename}")
    cpu_verified=verify(cpu_bundle) if cpu_bundle else None
    if platform == "vercel" and not cpu_verified:
        raise ValueError("A full Vercel release requires both CPU bundles")
    output.mkdir(mode=0o700, parents=True)
    site = output / "website"
    site.mkdir()
    for folder in ("app", "static"):
        copytree(root / "website" / folder, site / folder, ignore=ignore_patterns("__pycache__", "*.pyc"))
    for name in ("requirements.txt", "requirements-coordination.txt"):
        copy2(root / "website" / name, site / name)
    dest = Path("data/raw/oedb_electrolytes_v2026_05_11.csv")
    (output / dest.parent).mkdir(parents=True)
    copy2(root / dest, output / dest)
    private = output / "private-coordination"
    private.mkdir()
    for filename in DIGESTS:
        copy2(bundle / filename, private / filename)
    if cpu_verified:
        source, manifest=cpu_verified
        deploy=output/"private-cpu"
        deploy.mkdir()
        for name in ["manifest.json", *manifest["sha256"]]:
            copy2(source/name,deploy/name)
    if case_a:
        pin = digest(case_a/"manifest.json")
        verified, meta = checked_files(case_a, pin)
        target = output/"private-case-a"
        target.mkdir()
        for name in ("manifest.json", *meta["sha256"]):
            copy2(verified/name,target/name)
        (target/"pin.sha256").write_text(pin+"\n", encoding="ascii")
    if research:
        copy2(research, output/"private-research.json")
    if platform == "vercel":
        requirements = (site / "requirements.txt").read_text(encoding="utf-8").splitlines()
        requirements += [
            line for line in (site / "requirements-coordination.txt").read_text(encoding="utf-8").splitlines()
            if not line.startswith("-r ")
        ]
        (output / "requirements.txt").write_text("\n".join(requirements) + "\n", encoding="utf-8")
        # Keep individual uploads below the connector's limit after base64 encoding.
        part_size = 9 * 1024 * 1024
        for name in ("ca.joblib", "cs.joblib"):
            model = private / name
            if model.stat().st_size <= part_size:
                continue
            with model.open("rb") as source:
                for index, part in enumerate(iter(lambda: source.read(part_size), b"")):
                    (private / f"{name}.part{index:02d}").write_bytes(part)
            model.unlink()
        for path in (root / "website" / "deploy" / "vercel").iterdir():
            if path.is_file():
                copy2(path, output / path.name)
    else:
        docker = (root / "website/Dockerfile").read_text(encoding="utf-8")
        docker = docker.replace("USER 10001", "COPY private-coordination /srv/private-coordination\nENV COORDINATION_BUNDLE=/srv/private-coordination\nUSER 10001")
        if cpu_verified:
            docker = docker.replace("USER 10001", "COPY private-cpu /srv/private-cpu\nENV ATLAS_CPU_BUNDLE=/srv/private-cpu ATLAS_REQUIRE_MODELS=1\nUSER 10001")
        if case_a:
            docker = docker.replace("USER 10001", f"COPY private-case-a /srv/private-case-a\nENV ATLAS_CASE_A_BUNDLE=/srv/private-case-a ATLAS_CASE_A_MANIFEST_SHA256={pin}\nUSER 10001")
        if research:
            docker = docker.replace("USER 10001","COPY private-research.json /srv/private-research.json\nENV ATLAS_RESEARCH_DATA=/srv/private-research.json\nUSER 10001")
        (site / "Dockerfile").write_text(docker, encoding="utf-8")
        copy2(root / "railway.toml", output / "railway.toml")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpu-bundle", type=Path)
    parser.add_argument("--platform", choices=["railway", "vercel"], default="railway")
    parser.add_argument("--case-a",type=Path)
    parser.add_argument("--research",type=Path)
    args = parser.parse_args()
    print(build(args.bundle, args.output, args.cpu_bundle, args.platform, args.case_a, args.research))
