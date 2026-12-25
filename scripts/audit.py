"""Check the staged Git tree, reachable history and optional Windows payload.

Run from a complete clone after staging release inputs. This checks common
accidents, not every possible secret. Review the actual diff before publishing.
No matched credential or local path is printed.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ART = {"assets/cuetern.png", "assets/flight.png", "docs/images/call-controls.gif", "docs/images/motion.gif",
       *("docs/images/" + name + ".png" for name in (
    "start", "calling", "app-choice", "plan", "compact-ready", "compact-call", "compact-progress"))}
EXT = {".py", ".ps1", ".cs", ".xaml", ".md", ".txt", ".json", ".toml", ".yml", ".yaml"}
# The full-history scan also checks the earlier project's design guide.
DESIGN_SKILL = {f".agents/skills/cuetern-{theme}/{file}"
                for theme in ("fluent", "apple") for file in ("SKILL.md", "agents/openai.yaml")}
SPECIAL = {".env.example", ".gitignore", ".gitattributes", "LICENSE", "NOTICE"}
AREAS = {"assets", "docs", "licenses", "scripts", "src", "tests", "third_party", ".github"}
PATTERNS = {
    "API or service token": rb"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}",
    "private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "Windows account path": rb"(?i)[a-z]:[\\/]+users[\\/]+(?!public[\\/]+)[^\\/\s]+[\\/]+",
    "Windows account SID": rb"S-1-5-21-(?:[0-9]{6,11}-){3}\d+",
    "encrypted profile data": rb"AQAAANCMnd8BFdERjHoAwE/Cl\+s",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check_content(name, data):
    raw = data.replace(b"\0", b"")
    for reason, pattern in PATTERNS.items():
        if re.search(pattern, raw):
            raise ValueError(f"{reason} in {name}")
    if b"\x01\0\0\0\xd0\x8c\x9d\xdf\x01\x15\xd1\x11\x8c\x7a\0\xc0\x4f\xc2\x97\xeb" in data:
        raise ValueError("DPAPI blob in " + name)


def check_source(name, mode):
    path = PurePosixPath(name)
    if mode not in {b"100644", b"100755"} or path.is_absolute() or "\\" in name:
        raise ValueError("Unsupported tree entry")
    if any(part.lower() in {".build", ".git", "cache", "runs", "qa", "screenshots",
                         "captures", "credentials", "private", "user-data", "logs", ".venv"}
           or part.lower().startswith(".env") and name != ".env.example" for part in path.parts):
        raise ValueError("Private file or directory in Git")
    if len(path.parts) > 1 and path.parts[0] not in AREAS and name not in DESIGN_SKILL:
        raise ValueError("Unexpected source directory")
    if name in SPECIAL or name in ART or path.suffix in EXT:
        return
    if path.name in {"LICENSE", "NOTICE"} or path.parts[0] == "licenses" and not path.suffix:
        return
    raise ValueError("Unapproved source file type " + path.suffix)


def audit_git():
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("A full clone is required")
    commits = git("rev-list", "--all").splitlines()
    seen = {}
    for commit in [None, *commits]:
        if commit:
            check_content("commit metadata", git("cat-file", "commit", commit))
            entries = git("ls-tree", "-r", "-z", commit)
        else:
            entries = git("ls-files", "--stage", "-z")
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            prefix, raw = entry.split(b"\t", 1)
            name = raw.decode("utf-8")
            mode, middle, last = prefix.split()
            if commit is None and last != b"0":
                raise ValueError("Unresolved index entries")
            oid = last if commit else middle
            check_source(name, mode)
            seen.setdefault(oid, name)
    if not seen:
        raise ValueError("No files staged")
    ids = list(seen)
    for start in range(0, len(ids), 64):
        group = ids[start:start + 64]
        records = subprocess.check_output(["git", "cat-file", "--batch"], cwd=ROOT,
                                          input=b"\n".join(group) + b"\n")
        at = 0
        for oid in group:
            end = records.index(b"\n", at)
            actual, kind, size = records[at:end].split()
            if actual != oid or kind != b"blob":
                raise ValueError("Invalid Git object")
            at = end + 1 + int(size)
            check_content(seen[oid], records[end + 1:at])
            at += 1
    print(f"Git checked {len(seen)} unique blobs, {len(commits)} reachable commits and the index.")


def audit_downloads(directory):
    wheels = json.loads((ROOT / "scripts/wheels.lock.json").read_bytes())
    runtime = json.loads((ROOT / "scripts/assets.lock.json").read_bytes())
    report = (ROOT / "licenses/Runtime-packages.md").read_text(encoding="utf-8")
    extra = {"rapidocr-onnxruntime": "RapidOCR-LICENSE", "sherpa-onnx-core": "sherpa-onnx-LICENSE"}
    origins = {}
    for wheel in wheels:
        name = wheel["filename"]
        if origins.setdefault(name, wheel)["sha256"] != wheel["sha256"] or wheel["sha256"] not in report:
            raise ValueError("Inconsistent dependency inventory")
    items = dict(origins)
    items["python.tar.gz"] = runtime["python"]
    for model in [runtime["xasr"], *runtime["files"]]:
        items[model["name"]] = model
    for name, item in items.items():
        path = directory / name
        with path.open("rb") as source:
            if path.stat().st_size != item["size"] or hashlib.file_digest(source, "sha256").hexdigest() != item["sha256"]:
                raise ValueError("Download mismatch for " + name)
        if name not in origins:
            continue
        project = item["name"]
        with zipfile.ZipFile(path) as z:
            notices = [n for n in z.namelist() if not n.endswith("/") and
                       re.search(r"(^|/)(COPYING|LICEN[CS]E|NOTICE|AUTHORS?|copyright)", n, re.I)]
        if not notices and (project not in extra or not (ROOT / "licenses" / extra[project]).is_file()):
            raise ValueError("Review third-party attribution for " + project)
    print(f"Checked {len(origins)} distinct wheels, {len(items)-len(origins)} other downloads and notice coverage.")


def audit_setup(directory):
    from package import payload
    installer = (directory / "CueTern-Setup-x64.exe").read_bytes()
    check_content("installer", installer)
    package_file = directory / "payload.zip"
    if installer.count(package_file.read_bytes()) != 1:
        raise ValueError("Embedded payload mismatch")
    expected = dict(payload(directory / "bin"))
    with zipfile.ZipFile(package_file) as z:
        index = json.loads(z.read("manifest.json"))
        if len(z.namelist()) != len(index) + 1 or set(index) != set(expected):
            raise ValueError("Unexpected payload inventory")
        for name, source in expected.items():
            data = z.read(name)
            check_content(name, data)
            if data != source or index[name] != hashlib.sha256(data).hexdigest():
                raise ValueError("Payload differs from input " + name)
    print(f"Installer checked {len(index)} files and embedded archive. SHA-256 {hashlib.sha256(installer).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, help="also verify installer in this build directory")
    parser.add_argument("--cache", type=Path, help="check a --verify-install download cache and notice coverage")
    args = parser.parse_args()
    try:
        audit_git()
        if args.build:
            audit_setup(args.build.resolve())
        if args.cache:
            audit_downloads(args.cache.resolve())
    except ValueError as exc:
        sys.exit(str(exc))
