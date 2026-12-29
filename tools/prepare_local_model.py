"""Optional Windows CUDA local evaluation setup. Download only on explicit invocation."""

import hashlib
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / ".local"
RELEASE = "https://github.com/ggml-org/llama.cpp/releases/download/b13792/"
MODEL = "https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/8d43d974efc48399cb58957ad49c8b26bf5a109c/"
FILES = [
    (
        RELEASE + "llama-b13792-bin-win-cuda-12.4-x64.zip",
        392945431,
        "b15bb98c252458713926d0a3dc3140d71592e9c751b5cc6bba17423a2ca49a26",
    ),
    (
        RELEASE + "cudart-llama-bin-win-cuda-12.4-x64.zip",
        391443627,
        "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
    ),
    (
        MODEL + "Qwen3.5-4B-Q4_K_M.gguf",
        3032091584,
        "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14",
    ),
]


def download(entry):
    url, size, digest = entry
    final = ROOT / url.split("/")[-1]
    partial = final.with_suffix(final.suffix + ".part")
    path = final if final.exists() else partial
    for attempt in range(6):
        n = path.stat().st_size if path.exists() else 0
        if n == size or path == final:
            break
        try:
            with urlopen(Request(url, headers={"Range": f"bytes={n}-"}), timeout=90) as r:
                if n and not r.headers.get("Content-Range", "").startswith(f"bytes {n}-"):
                    raise ValueError("Remote did not resume at expected position")
                with path.open("ab") as f:
                    shutil.copyfileobj(r, f, 1024 * 1024)
        except OSError as e:
            print(final.name, type(e).__name__, n, flush=True)
            time.sleep(1 + attempt)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Invalid or incomplete download: {path}")
    if path == partial:
        path.replace(final)
    print("Verified", final.name, flush=True)
    return final


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        files = list(pool.map(download, FILES))
    for archive in files[:2]:
        with zipfile.ZipFile(archive) as z:
            z.extractall(ROOT / "llama")
    print("Prepared local evaluation runtime in", ROOT)
