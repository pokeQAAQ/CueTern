"""Assemble CueTern from an explicit source allowlist. Never zip a working install."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

BASE=Path(__file__).resolve().parents[1]
MODULES={
    "core":"worker service dialog flow pace outcomes",
    "voice":"duplex phone live_asr speech voicegate steer proofread microphone speaker",
    "vision":"locator cooperate field_proof field_surface field_pixels field_layout field_receipt",
    "agent":"economy guidance surface deliberation research tactics intents goal intent_plan field_action field_choice field_path pilot decisions native_tasks sequence motion desktop_scroll desktop_trail web_plan web_intent web_tasks web_agent web_evidence mine_solver search_entry",
    "integrations":"mumu launch app_windows gpu guides noca_bridge noca_host web_session web_pages web_view mine_web skirmish battlefield",
}


def blob_id(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()


def payload(binaries):
    def read(name):
        path=(BASE/name).resolve()
        if not path.is_relative_to(BASE):
            raise ValueError(name)
        return path.read_bytes()

    yield "CueTern.exe",(binaries/"CueTern.exe").read_bytes()
    yield "panel/Locate.exe",(binaries/"Locate.exe").read_bytes()
    for directory,names in MODULES.items():
        for n in names.split():
            yield f"panel/{n}.py",read(f"src/{directory}/{n}.py")
    for name in ("bootstrap.py","assets.lock.json","wheels.lock.json"):
        yield "scripts/"+name,read("scripts/"+name)
    for name in ("LICENSE","NOTICE","THIRD_PARTY_NOTICES.md","SECURITY.md","README.md","README_EN.md",
                 "CONTRIBUTING.md","CHANGELOG.md","assets/cuetern.png","docs/getting-started.md",
                 "docs/architecture.md","docs/validation.md","docs/brand.md","docs/images/compact-ready.png",
                 "docs/images/calling.png","docs/images/plan.png","docs/images/compact-call.png","docs/images/app-choice.png",
                 "docs/images/compact-progress.png","docs/images/start.png",
                 "docs/images/call-controls.gif","docs/images/motion.gif"):
        yield name,read(name)
    for f in sorted((BASE/"licenses").rglob("*")):
        if f.is_file() and f.suffix.lower() in {"",".txt",".md"}:
            rel=f.relative_to(BASE).as_posix()
            yield rel,read(rel)
    for origin,path,prefix,field in (
        ("third_party/freefall-origin.json","third_party/freefall","panel/freefall","sha256"),
        ("third_party/noca/ORIGIN.json","third_party/noca","panel/vendor/noca","files"),
    ):
        info=read(origin)
        yield "licenses/"+("Freefall-origin.json" if field=="sha256" else "NVIDIA-NOCA-origin.json"),info
        for name,expected in json.loads(info)[field].items():
            data=read(path+"/"+name)
            actual=hashlib.sha256(data).hexdigest() if field=="sha256" else blob_id(data)
            if actual!=expected:
                raise ValueError("Upstream file changed: "+name)
            yield prefix+"/"+name,data


def package(binaries,output):
    hashes={}
    output.parent.mkdir(exist_ok=True,parents=True)
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        for path,data in payload(binaries):
            if Path(path).is_absolute() or ".." in path.split("/") or path in hashes:
                raise ValueError("Invalid archive path "+path)
            if path.lower().endswith((".dpapi",".pyc",".jpg",".log",".wav",".jsonl",".env",".pem")):
                raise ValueError("Prohibited file "+path)
            if re.search(rb"sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}",data.replace(b"\x00",b"")):
                raise ValueError("Potential credential in "+path)
            hashes[path]=hashlib.sha256(data).hexdigest()
            z.writestr(path,data)
        z.writestr("manifest.json",json.dumps(hashes,indent=2,sort_keys=True))
    with zipfile.ZipFile(output) as z:
        if z.testzip() or any(hashlib.sha256(z.read(p)).hexdigest()!=d for p,d in hashes.items()):
            raise RuntimeError("Payload integrity check failed")
    print(f"{len(hashes)} verified files in {output.name}")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--bin",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    package(args.bin,args.out)
