"""Optional, self-contained 9B development comparison. Does not change the desk."""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import socket
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from urllib.request import ProxyHandler, Request, build_opener

from relay import delegation, intake
from relay.cases import ROOT
from relay.model import Model, ModelError, _LocalOnly
from tools.intent_study import study
from tools.prepare_local_model import download

LARGE = (
    "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/"
    "3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf",
    5680522464,
    "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
)
LOCAL = ROOT / ".local"
ADDRESS = "http://127.0.0.1:18432"


@contextmanager
def temporary_model():
    """Run only the verified local model. Own the child and dispose of it on exit."""
    executable = LOCAL / "llama/llama-server.exe"
    weight = LOCAL / LARGE[0].split("/")[-1]
    if not executable.is_file() or not weight.is_file():
        raise RuntimeError("Prepare the local CUDA runtime and optional model first")
    with weight.open("rb") as f:
        if weight.stat().st_size != LARGE[1] or hashlib.file_digest(f, "sha256").hexdigest() != LARGE[2]:
            raise RuntimeError("Unverified 9B file")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 18432))
    http = build_opener(ProxyHandler({}), _LocalOnly)
    with TemporaryDirectory(dir=LOCAL) as folder:
        key = secrets.token_hex(32)
        path = Path(folder) / "trial.key"
        path.write_text(key, encoding="ascii")
        args = [
            str(executable),
            "-m",
            str(weight),
            "--alias",
            "relay-9b",
            "--host",
            "127.0.0.1",
            "--port",
            "18432",
            "--parallel",
            "1",
            "--ctx-size",
            "8192",
            "--n-gpu-layers",
            "all",
            "--no-webui",
            "--reasoning",
            "off",
            "--threads",
            "4",
            "--api-key-file",
            str(path),
            "--no-slots",
            "--log-disable",
            "--no-cache-prompt",
            "--no-cache-idle-slots",
        ]
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(80):
                if proc.poll() is not None:
                    raise RuntimeError("Could not start 9B trial")
                try:
                    with http.open(ADDRESS + "/health", timeout=2) as r:
                        if json.load(r).get("status") == "ok":
                            break
                except (OSError, ValueError):
                    pass
                sleep(0.5)
            else:
                raise RuntimeError("9B is not ready")

            class Large(Model):
                def choose(self, system, prompt, actions, *, name="policy"):
                    if not actions or proc.poll() is not None:
                        raise ModelError("Unavailable 9B trial")
                    payload = {
                        "model": "relay-9b",
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": prompt},
                        ],
                        "temperature": self.temperature,
                        "seed": self.seed,
                        "max_tokens": 64,
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {
                                "name": "choice",
                                "strict": True,
                                "schema": {
                                    "type": "object",
                                    "properties": {"choice": {"type": "string", "enum": actions}},
                                    "required": ["choice"],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    start = perf_counter()
                    req = Request(
                        ADDRESS + "/v1/chat/completions",
                        data=json.dumps(payload, ensure_ascii=False).encode(),
                        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                    )
                    try:
                        with http.open(req, timeout=45) as response:
                            raw = json.load(response)
                        self.observations.append(
                            {
                                "stage": name,
                                "input": raw["usage"]["prompt_tokens"],
                                "output": raw["usage"]["completion_tokens"],
                                "ms": round((perf_counter() - start) * 1000, 2),
                            }
                        )
                        action = json.loads(raw["choices"][0]["message"]["content"])["choice"]
                    except (OSError, ValueError, KeyError, IndexError, TypeError):
                        raise ModelError("Invalid 9B response") from None
                    if action not in actions:
                        raise ModelError("Invalid 9B choice")
                    return action

            Large().choose("Select one.", "Ready?", ["yes"], name="warmup")
            yield Large
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Download the optional 5.68 GB 9B GGUF")
    parser.add_argument("--out", type=Path, help="Compare both policies on public cases, save new aggregate")
    args = parser.parse_args()
    if args.prepare:
        LOCAL.mkdir(exist_ok=True)
        download(LARGE)
    if args.out:
        if args.out.exists():
            parser.error("Select a new output")
        with temporary_model() as factory:
            result = study({"9b_grounded": (intake.run, factory), "9b_delegation": (delegation.run, factory)})
        with args.out.open("x", encoding="utf8") as handle:
            handle.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
    elif not args.prepare:
        parser.print_help()
