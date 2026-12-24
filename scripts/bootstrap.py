"""Install pinned packages and speech models into an isolated Windows runtime.

Invoked by CueTern-Setup.exe with a private Python build. All downloads are
verified before pip or the model loader sees a file. No system pip or PATH edits.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import urllib.parse


HERE=Path(__file__).resolve().parent
LOCK=json.loads((HERE/"assets.lock.json").read_text(encoding="utf8"))
WHEELS=json.loads((HERE/"wheels.lock.json").read_text(encoding="utf8"))
SOURCES={"files.pythonhosted.org","github.com","huggingface.co","raw.githubusercontent.com"}
progress_lock=threading.Lock()


def report(percent,message):
    print(f"{percent}|{message}",flush=True)


def digest(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh,"sha256").hexdigest()


def verify(path,item):
    return path.is_file() and path.stat().st_size==item["size"] and digest(path)==item["sha256"]


def fetch(item,cache,offline):
    name=item.get("filename",item["name"])
    if Path(name).name!=name or name in {".",".."}:
        raise ValueError("invalid file name")
    url=urllib.parse.urlsplit(item["url"])
    if url.scheme!="https" or url.hostname not in SOURCES or url.username is not None:
        raise ValueError("unexpected host")
    dest=cache/name
    if verify(dest,item):
        return dest
    if offline:
        raise RuntimeError("缺少离线文件 "+name)
    part=cache/(name+".part")
    for n in range(3):
        try:
            req=urllib.request.Request(item["url"],headers={"User-Agent":"CueTern-Setup/1.0"})
            with urllib.request.urlopen(req,timeout=75) as source,part.open("wb") as f:
                if not source.url.startswith("https://"):
                    raise ValueError("insecure redirect")
                size=0
                while chunk:=source.read(256*1024):
                    size+=len(chunk)
                    if size>item["size"]:
                        raise ValueError("unexpected size")
                    f.write(chunk)
            if not verify(part,item):
                raise ValueError("checksum")
            os.replace(part,dest)
            return dest
        except (OSError,ValueError) as exc:
            if n==2:
                raise RuntimeError(f"{url.hostname} 下载或校验失败 · {name} ({type(exc).__name__})") from None
            time.sleep(1+n)
    raise RuntimeError("download failed")


def download(cache,offline):
    items={x["filename"]:x for x in WHEELS}
    for x in [LOCK["xasr"],*LOCK["files"]]:
        items[x["name"]]=x
    total=sum(x["size"] for x in items.values())
    done=0
    def job(item):
        nonlocal done
        path=fetch(item,cache,offline)
        with progress_lock:
            done+=item["size"]
            report(15+int(47*done/total),f"已校验 {done//1048576} / {total//1048576} MB")
        return path
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(job,sorted(items.values(),key=lambda x:-x["size"])))


def install_packages(root,cache):
    for i,group in enumerate(("core","streaming","ocr","noca_runtime")):
        label=("基础运行库","实时语音","本机文字识别","Windows 控件支持")[i]
        report(64+i*5,"正在安装"+label)
        target=(root/"python"/"Lib"/"site-packages" if group=="core" else root/"panel"/group)
        target.mkdir(exist_ok=True,parents=True)
        entries=[x for x in WHEELS if x["group"]==group]
        lines=[x["name"]+"=="+x["version"]+" --hash=sha256:"+x["sha256"] for x in entries]
        requirements=cache/("install-"+group+".txt")
        requirements.write_text("\n".join(lines)+"\n",encoding="ascii")
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(("PIP_","PYTHON"))}
        env["PIP_CONFIG_FILE"]=os.devnull
        script=[sys.executable,"-I","-B","-m","pip","--isolated","--disable-pip-version-check",
                "install","--no-index","--no-deps","--no-cache-dir","--no-compile",
                "--no-warn-script-location","--require-hashes","--only-binary",":all:",
                "--find-links",str(cache),"--target",str(target),"-r",str(requirements)]
        result=subprocess.run(script,capture_output=True,timeout=210,env=env,cwd=root)
        if result.returncode:
            raise RuntimeError(label+"安装失败。请检查可用空间和文件权限。")


def install_models(root,cache):
    report(85,"正在解包本地语音模型")
    panel=root/"panel"
    out=panel/"models"/"xasr"
    out.mkdir(exist_ok=True,parents=True)
    archive=LOCK["xasr"]
    found=set()
    with tarfile.open(cache/archive["name"],"r:bz2") as tar:
        for item in tar:
            name=PurePosixPath(item.name).name
            if not item.isfile() or name not in archive["members"]:
                continue
            if name in found or item.size>210000000:
                raise RuntimeError("unexpected model entry")
            with tar.extractfile(item) as source,(out/name).open("wb") as dest:
                shutil.copyfileobj(source,dest,262144)
            if digest(out/name)!=archive["members"][name]:
                raise RuntimeError("本机语音模型校验失败")
            found.add(name)
    if found!=set(archive["members"]):
        raise RuntimeError("incomplete speech model")
    for item in LOCK["files"]:
        target=(panel/item["file"]).resolve()
        if not target.is_relative_to(panel.resolve()):
            raise ValueError("unexpected output path")
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(cache/item["name"],target)
        if not verify(target,item):
            raise RuntimeError("安装后文件校验失败")


def check(root):
    report(94,"正在检查语音与屏幕引擎")
    sys.path.insert(0,str(root/"panel"))
    import worker
    from voicegate import model
    import live_asr
    import proofread
    model()
    live_asr.prepare()
    if not proofread.warm().result(timeout=55):
        raise RuntimeError("二次识别模型校验失败")
    import sounddevice
    import rapidocr_onnxruntime
    import duplex
    duplex.recognizer_libraries()
    import win32crypt
    if not (root/"panel"/"Locate.exe").is_file():
        raise RuntimeError("未找到控件定位程序")
    result=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(root/"panel"/"noca_host.py")],
                          input=b"",capture_output=True,cwd=root,timeout=24)
    if result.returncode:
        raise RuntimeError("控件支持库检查失败")
    report(98,"已完成本机检查")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    root=HERE.parent
    if Path(sys.executable).resolve().parent!=(root/"python").resolve():
        raise RuntimeError("请使用安装器自带的 Python 环境")
    if args.check:
        check(root)
        return
    cache=args.cache.resolve()
    cache.mkdir(exist_ok=True,parents=True)
    report(15,"正在下载并校验组件")
    download(cache,args.offline)
    install_packages(root,cache)
    install_models(root,cache)
    # A fresh process is needed to process pywin32's .pth after installation.
    p=subprocess.run([sys.executable,"-I","-B","-X","utf8",__file__,"--check","--cache",str(cache)],cwd=root)
    if p.returncode:
        raise SystemExit(p.returncode)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        details=str(exc)[:156] if isinstance(exc,RuntimeError) else (type(exc).__name__+" "+str(getattr(exc,"name","") or ""))
        report(-1,details)
        raise SystemExit(2)
