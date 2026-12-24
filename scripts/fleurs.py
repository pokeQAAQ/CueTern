"""Fetch 44 dev and 44 test examples of Mandarin FLEURS for local evaluation.

Google FLEURS (CC BY 4.0) https://huggingface.co/datasets/google/fleurs
No archive paths are extracted. Only the WAVs referenced by the transcripts
and the matching TSVs are stored under the ignored build directory.
"""
from pathlib import Path, PurePosixPath
import re
import tarfile
from urllib.request import Request, urlopen

REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
URL = f"https://huggingface.co/datasets/google/fleurs/resolve/{REVISION}/data/cmn_hans_cn/"
BASE = Path(__file__).resolve().parents[1] / ".build" / "fleurs"
COUNT = 44


def fetch(split):
    folder = BASE / split
    folder.mkdir(exist_ok=True, parents=True)
    with urlopen(URL + split + ".tsv", timeout=50) as response:
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Unexpected transcript size")
    rows = (line.split("\t") for line in raw.decode("utf-8").splitlines())
    files = {r[1] for r in rows if len(r) >= 4 and re.fullmatch(r"[0-9]+\.wav", r[1])}
    if len(files) < COUNT:
        raise ValueError("Unexpected transcript format")
    request = Request(URL + "audio/" + split + ".tar.gz", headers={"Range": "bytes=0-41943039"})
    saved = set()
    with urlopen(request, timeout=90) as response:
        with tarfile.open(fileobj=response, mode="r|gz") as archive:
            for member in archive:
                name = PurePosixPath(member.name).name
                if not member.isfile() or name not in files or not 44 <= member.size < 1_800_000:
                    continue
                wav = archive.extractfile(member).read()
                if wav[:4] != b"RIFF" or wav[20:28] != b"\x03\0\x01\0\x80>\0\0":
                    raise ValueError("Unexpected WAV format")
                target = folder / name
                if target.is_symlink():
                    raise ValueError("Unexpected local symlink")
                target.write_bytes(wav)
                saved.add(name)
                if len(saved) == COUNT:
                    break
    if len(saved) != COUNT or {f.name for f in folder.glob("*.wav")} != saved:
        raise ValueError("Unexpected sample count. Use a fresh .build/fleurs directory.")
    (folder / "transcript.tsv").write_bytes(raw)
    print(f"FLEURS {split} · {len(saved)} files", flush=True)


if __name__ == "__main__":
    for part in ("dev", "test"):
        fetch(part)
