"""Build or verify a reproducible, offline Relay public source bundle (Python 3.11+)."""

from __future__ import annotations

import argparse
import binascii
import hashlib
import io
import json
import re
import stat
import struct
import sys
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE = 6 * 1024 * 1024
MAX_ZIP = 24 * 1024 * 1024

# Only direct children of these source directories are inventoried. Never walk the
# repository, inspect git's index, or take inputs from a list supplied by a caller.
SOURCES = {
    "relay": {
        f"{name}.py"
        for name in (
            "__init__ bench cases cloud controls demo desk engine experience feedback grader ledger "
            "meko model pairs preview release request retrieval server telemetry transfer workshop world"
        ).split()
    },
    "tests": {"__init__.py", "stress_support.py"}
    | {
        f"test_{name}.py"
        for name in (
            "authority bench cloud contract_audit controls desk feedback field_study induction_lab "
            "ledger meko outcome_audit package_release pairs preview release retrieval telemetry transfer workshop"
        ).split()
    },
    "tools": {
        f"{name}.py"
        for name in (
            "capture_demo check_ledger check_meko check_ui experience field_study induction_lab "
            "online_trial package_release paired_cloud paraphrase prepare_local_model review_evidence verify_handoff"
        ).split()
    }
    | {"start_model.ps1", "stop_model.ps1"},
    "web/src": set(
        (
            "data.ts desk.css Desk.tsx Dialog.tsx experiment.css Handoff.tsx Lab.tsx main.tsx "
            "pages.css Preview.tsx Proof.tsx Reports.tsx responsive.css style.css Trace.tsx"
        ).split()
    ),
    "web/public": {"relay.svg"},
    "web/dist": {"index.html", "relay.svg"},
}
JURY = {
    "DEMO.md",
    "EVIDENCE.md",
    "ARCHITECTURE.md",
    "SETUP.md",
    "SUBMISSION.md",
    "desk.png",
    "lab.png",
    "preview.png",
}
PENDING = {"README.md", "tools/start_desk.ps1", "tools/stop_desk.ps1"} | {
    "docs/jury/" + name for name in JURY
}
# Optional source additions during the current study. No directory wildcards.
EXTENSIONS = {
    "tools/reply_trial.py",
    "relay/reviews.py", "tests/test_reviews.py",
    "web/src/StudyDetails.tsx",
    "relay/mandate.py",
    "tools/editor_trial.py",
    "tests/test_editor.py",
    "relay/receiver.py",
    "tools/receiver_trial.py",
    "tests/test_receiver.py",
    "tools/workflow_trial.py",
    "tests/test_workflow_trial.py",
    "tests/test_ticket_inventory.py",
    "tools/ticket_inventory.py",
    "web/src/trials.ts",
    "tools/shift_trial.py",
    "tests/test_shift.py",
    "relay/precedent.py",
    "tools/precedent_trial.py",
    "tests/test_precedent.py",
    "tests/test_delegation.py",
    "tests/test_permission_eval.py",
    "tools/followup_study.py",
    "relay/followup.py",
    "tools/permission_eval.py",
    "relay/portable.py",
    "tools/portable_trial.py",
    "tests/test_portable.py",
    "tools/size_trial.py",
    "relay/delegation.py",
    "tools/intent_study.py",
    "relay/intake.py",
    "tools/intake_study.py",
    "tools/compare_versions.py",
    "tests/test_intake.py",
    "tests/test_versions.py",
    "tests/test_paraphrase.py",
    "web/src/Scorecard.tsx",
    "web/src/scorecard.css",
    "relay/refinement.py",
    "tools/refinement_trial.py",
    "tests/test_refinement.py",
    "tools/known_fixes.py",
    "tests/test_known_fixes.py",
    "tools/consent_eval.py",
    "tests/test_consent_eval.py",
    "web/src/Evidence.tsx",
}
# Hashes of reviewed public data (LF). Never generate this list by scanning a data directory.
APPROVED = {
    "docs/agents/runs/reply-clicks.json": "65a219850e2924d40adaf491f13f34f623a9a64e0534b90888889d709e058a55",
    "docs/agents/runs/editor-blind.json": "2dd27193fc27af008d778826210c6e87d8251b155cef037fa5095255dc2e291a",
    "docs/agents/runs/editor-public.json": "4f19e264ae1ef0a1d926ff1a008bd44360690fb286070ab2f818d20f5e930074",
    "docs/agents/protocol-editor.json": "dec587da51b125a0542933fba3dc67fce668506f382238ca60c88eda329ed907",
    "docs/agents/runs/receiver-offline.json": "9b0a883a62a1ab41d802a5bccdcc54042a74e85778a8c4fed547698521e64c06",
    "docs/agents/runs/receiver-live.json": "d6a0a46424655554ec035cfd68529b1e248045baaf1125ca09360cf08d106fae",
    "docs/agents/runs/workflow-snapshot.json": "9c256eaee0bfb793b84c35b68803a905b5f8eafc7bb7b2f0d724784b2d898a8b",
    "docs/agents/runs/ticket-inventory.json": "f0e3b8e418738df81dafd10ef14d383f460dec6c16e78fa341b39b431bd1c0a0",
    "docs/agents/runs/preview-transfer-02.json": "7d2e3d27c47774e4be6f0c639c6ef798e5741c6be509d44d877270dc0d772c71",
    "docs/agents/runs/shift-live.json": "3a803394776af08e4b7bddae839a86dd5866343eec4ea76df2d4c1468ce38c41",
    "docs/agents/runs/shift-models.json": "e90774205ee306045d8d64c24e53c92ace81f15bee15d8a265d43e2251750525",
    "docs/agents/runs/shift-rules.json": "d93b055645c83aea42153149c3a3695b9e61c880e52c060fde1f8b761c22a343",
    "docs/agents/research/shift-pairs.json": "7e130843105088af0f3fadae6729de75bd4f8514b97d1cfe811dfc155dccb76b",
    "docs/agents/runs/precedents-01.json": "f10a6afd72b40df6d0c06d6d9f54d08585ea942f67ba6acd168027a70ac560a4",
    "docs/agents/runs/precedents-02.json": "414490c3f5300a6158904dff72f0e45c61984196d3a7de297ea5e6a72024301f",
    "docs/agents/runs/consent-v2.json": "32ef85a639cffec352ccbbb6b389211251ad678c5b2fbb1980a16a8cdbcc1485",
    "docs/agents/runs/scope-v3.json": "fc98c753a0eba4ba659ed9aebca8328e25eafe1bb17fca826dda38f723396344",
    "docs/agents/runs/policy-v3.json": "1bd4a933af0389752d94bc766fb21b6413f058bf00fadfdb4ef7012b37d19db1",
    "docs/agents/runs/reply-v3.json": "2ac3260f37e89851c1b21d9b8d24487ee0bc6cfb3a0488cf1e487185f6bcbdad",
    "docs/agents/protocol-consent-v2.json": "07b093e1521432dee412421272b36b25edb93b6bfd97d5dbb4f40e5f39444539",
    "docs/agents/runs/preview-transfer-01.json": "89f49f71d676f7a526e1edda2260b373c21654c3b26af5b40546d0975c4f40bd",
    "docs/agents/runs/preview-cold.json": "3f9793b4a93a8e43d2d89e25568248bdfdd8cb1e334d4065acdfcc6fef666426",
    "docs/agents/runs/pairs-cloud-v2.json": "4bfecc9858435ee6bb85fd015cd7ff8117a508c5e91aff870f6b28c9d349cfb1",
    "docs/agents/research/intent-pairs.json": "23dbfaa25ea8c2840977279ad2a558f33b8f0b6cd5ca7fe97feea50b3f14d510",
    "docs/agents/runs/handoff-03.json": "a00bfab70b3c002536ef8189463cbb5c93bd3851703077b04ad2d09e18f5e00a",
    "docs/agents/runs/controls-v2.json": "09cd576127d83d41f0e7d6eff96fedf84200487bc7fefd6fb659ad36e2e2d075",
    "docs/agents/runs/pairs-03.json": "d7018489ffea8906e54a3d37285025924c2a8f6e2bc3a7a30e3d212fdaff57c2",
    "docs/agents/runs/consent-v1.json": "fd6388a9e100a098f098152377fada0c5c80cd7a1f0e214947aae4d6dbf0b96c",
    "docs/agents/runs/holdout-v2.json": "985b7def1496e05d25a04ecb9f2f1074ddfe515e949fe6b6edab48de8c3dbcbe",
    "docs/agents/runs/holdout-v2-settings.json": "434757bdecc5fec621e7f54596c9635939c47d614e9f4466587bd656a1235ba4",
    "docs/agents/runs/refinement-01.json": "97d900c7b2f3bc68d431a0e79fb804e2475cfe566170aa6a1473d7dca5e6e40d",
    "docs/agents/protocol-consent.json": "e1f755502fdd5e9ffc9aa7b86838962985e5d82dd3fd551c32b0cfce9cc5f4ab",
    "docs/agents/protocol-v2.json": "0f885a894b72b9fc4dd768188fff1d02d831db055950bc76545235f804e5a4a1",
    "docs/agents/runs/intake-v2.json": "eca698440a76b4e2c6ca1e55136050c0b47a76d0ea21b7323cc3197a3df011ed",
    "docs/agents/runs/dev-v2.json": "a6aab167588ca398710af6275654daffc2100fc98ddd697106072c54f8d4bb6f",
    "docs/agents/runs/dev-v2-settings.json": "c225693704ddc41e7d9fb6e27a5fd764504173cc4069d73d4eae0f787d377061",
    "docs/agents/runs/handoff-02.json": "0d7efb173a86cfc049a7c0bcff0641e6e6e06ee2aded543c5d84fe2c5fff346e",
    "benchmarks/intent-field.json": "4ee84e427431d45cb05d2ee92e30ce2510ea29305bfee42c882d1ebccf22dd37",
    "benchmarks/intent-challenge.json": "b19a17924922214c9b82ce04b9bf6ba93a685190d1b522ca87707206d5c2cd39",
    "docs/agents/protocol-v1.json": "f1ac91d81ed0e5edf784f3d0c9ff75370b8bbae17b0abe9c10fde3219565ddb3",
    "docs/agents/research/products-cases.json": "175de450361d4df5d1e6dc1b614ce0a644c28adb7ee826945ce24a380ce3de15",
    "docs/agents/research/paraphrase.json": "f7888ceaf908bde718f715f6041da8e56c61a77d8046f54f3cdd1f6b5fea1041",
    "docs/agents/runs/cloud-01.json": "141bad946b67704e93773774eee10b067bcc5e9941aa4d04de54f0ae81d3011e",
    "docs/agents/runs/controls.json": "07e974c85b0819a5fc58a98c1cac398a160340f85b577e55d19aff9b0c6c7048",
    "docs/agents/runs/dev-07.json": "1369e3c88cd02effda73e39337cb0a341a71900a99811757604158fca312743f",
    "docs/agents/runs/dev-07-settings.json": "7076dc5d6d9638ea2e76631eaf7c8f4d88c00f1be2f33700e223c3c9bf79f22d",
    "docs/agents/runs/field-01.json": "f66770d861284e55864678b08329fdd857e49dbe798604fb6a3c4e520e73da62",
    "docs/agents/runs/field-02.json": "102d4ddd086e8dc864fdd62f4b9103be2e630bcc4c46aef381ae1a633672fa8d",
    "docs/agents/runs/handoff-01.json": "c5973bc1c80e1fdcf255395953835c1edf57e9a4fbcc8d880037c77aad194fa4",
    "docs/agents/runs/handoff-01-followup.json": "82169607b24936f3989aa05120acaa031c6c633822b5a2524f003f1b682b72c6",
    "docs/agents/runs/pairs-cloud.json": "51f6c0a1f70cf68f4c9a69caa0ea655c654a915bf916226301bb7525fbe2c433",
    "docs/agents/runs/pairs.json": "1014d9379a2d5790b279c1a15e713d5a28ba9fb2a2de1d6f646177be03e7c7cc",
    "docs/agents/runs/release.json": "1962aea8e3d1cbdd7b5432d9ceb5db9a362e9af397a0d20e876f0919ac5ce0b3",
    "docs/agents/runs/stress-v4.json": "fa6a535b6058959819e8d8c569d5c2cf9411717f59e064ebf464d5ed1d99c061",
    "docs/agents/runs/holdout.json": "39e3453d05856e283ea410b02f64f5a63f645cc7a3e798a48d18d19ed514a846",
    "docs/agents/runs/holdout-settings.json": "3a9ed271b1f40399994dbe37988a68d02591f7efcb8e6cb4af4cb6442c079795",
    "docs/agents/runs/recording.json": "34ddd6bd8c3da556313f74ac8790aa1b12adc40d5a941f87a0876914a7316d0a",
    "web/package.json": "4ef96fa4c37719e2f6273cf8f738059df1f341b139f21f441f62f6438b83310a",
    "web/package-lock.json": "48eb9ea5f9cb98e7d345a495d4f8bea4dfb60def393d6f345cdb75824cfe7742",
}
FONTS = {
    "inter": "547e20084dd8c790810ed9d511253308763e1843eaf701fcb2119e6f317074fc",
    "manrope": "8f0d4877beac82c6ff9ebc3ea7192e5e711aec7dd6dce36fb82f1461544c4a46",
}
LICENSES = {
    "@fontsource-variable/inter": "6.0.1",
    "@fontsource-variable/manrope": "6.0.0",
    "@types/react": "19.3.4",
    "csstype": "3.2.4",
    "lucide-react": "1.96.0",
    "react": "19.3.1",
    "react-dom": "19.3.1",
    "rolldown": "1.6.0",
    "scheduler": "0.28.0",
    "vite": "8.4.6",
}
NOTICES = "THIRD_PARTY_NOTICES.md"
NOTICES_HASH = "ea069c8f7464c0e21a473b32994fb53686e04799c6c36c5eaf388d90a3c8d17a"
MANIFEST = "MANIFEST.sha256"
ATTRS = {
    ".gitattributes": b"* text=auto eol=lf\n*.png binary\n*.woff2 binary\n",
    ".gitignore": (
        b".env\n.env.*\n!.env.example\n.local/\n.venv/\n__pycache__/\n*.py[cod]\n"
        b"node_modules/\nbenchmarks/sealed/\n*.db*\n*.sqlite*\n*.log\n*.zip\n"
        b"*.gguf\n*.safetensors\n*.jsonl\n*.pem\n*.key\n*.csv\n"
    ),
}
ASSETS = "web/dist/assets/"
ASSET = re.compile(
    r"(?:index-[A-Za-z0-9_-]{8,16}\.(?:css|js)|"
    r"(?:inter|manrope)-latin-wght-normal-[A-Za-z0-9_-]{8,16}\.woff2)"
)


class Rejected(ValueError):
    """Only report allowlisted paths and fixed reasons. Never echo suspicious contents."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _path(root: Path, name: str, *, directory: bool = False) -> Path | None:
    """Inspect only explicit children. Reject links before opening their targets."""
    p = root
    parts = name.split("/")
    for i, part in enumerate(parts):
        p = p / part
        try:
            info = p.lstat()
        except FileNotFoundError:
            return None
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Rejected("Link or reparse point in candidate path")
        if directory or i != len(parts) - 1:
            if not stat.S_ISDIR(info.st_mode):
                raise Rejected("Invalid source directory")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
            raise Rejected("Unsafe or oversized source file")
    return p


def _read(root: Path, name: str) -> bytes | None:
    path = _path(root, name)
    if path is None:
        return None
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise Rejected("Oversized source file")
    return data


def _notices(root: Path) -> bytes:
    # A source archive can reproduce itself offline without installing Node.
    if _path(root, "web/node_modules", directory=True) is None:
        return (_read(root, NOTICES) or b"").replace(b"\r\n", b"\n")
    chunks = [b"# Third-party notices\n\nBundled web components, fonts and build helpers.\n"]
    for package, version in LICENSES.items():
        filename = "LICENSE.md" if package == "vite" else "LICENSE"
        body = _read(root, f"web/node_modules/{package}/{filename}")
        if not body:
            raise Rejected(f"Missing local npm license for {package}")
        chunks.append(f"\n## {package} {version}\n\n~~~text\n".encode())
        chunks.append(body.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n~~~\n")
    return b"".join(chunks)


# These are content tripwires, in addition to path and binary allowlists. No user-
# supplied skip patterns. Keep the narrow UUID exemption for the mock client test.
RULES = {
    "secret material": r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:github_pat_|gh[pousr]_|"
    r"sk[-_]|AKIA|ASIA|xox[baprs]-|AIza|mk[_-]|meko[_-])[a-z0-9_-]{14,}|"
    r"\beyJ[a-z0-9_-]{7,}\.[a-z0-9_-]{6,}\.[a-z0-9_-]{6,}|"
    r"\b(?:basic|bearer)[ \t]+[a-z0-9./_+=-]{6,}",
    "literal credential": r"""(?<![\w-])(?:[a-z0-9_]*?(?:api[_-]?key|password|passwd|secret|api[_-]?token|"""
    r"""access[_-]?token|refresh[_-]?token|private[_-]?key))["']?[ \t]*[:=][ \t]*["'][^\s,"']""",
    "literal identifier": r"""(?<![\w-])(?:[a-z_]*?(?:datapack[_-]?id|"""
    r"""account[_-]?id|user[_-]?id|agent[_-]?id|conversation[_-]?id|memory[_-]?id|"""
    r"""session[_-]?id|token))["']?[ \t]*[:=][ \t]*["'][\w./+%-]{12,}""",
    "environment value": r"""(?im)^\s*(?:export\s+|\$env:)?(?:MEKO_(?:API_KEY|DATAPACK_ID)|"""
    r"""[A-Z][A-Z_0-9]*_(?:API_KEY|ACCESS_TOKEN|PASSWORD|SECRET))\s*=[ \t]*["']?[\w./+-]+""",
    "URL credentials": r"\b[a-z][a-z0-9+.-]{1,15}://[\w.%+-]+(?::[^@\s/]+)?@",
    "personal path": r"(?<![A-Za-z0-9])(?:[a-z]:[\\/]|/(?:home|Users|root|private|mnt|Volumes|tmp|var|opt)/"
    r"[\w.-]+|file:(?://)?[/\\]|\\\\[\w.-]+\\[\w.-]+)",
    "email": r"[\w.%+-]+@(?!(?:example\.(?:org|com|net|invalid)|[\w.-]+\.test)\b)[\w.-]+\.[a-z]{2,}\b",
    "phone": r"(?<![\w.])1[3-9]\d{9}(?![\w.])",
    "UUID": r"\b(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32})\b",
}
MOCK_UUID_DIGEST = "986c0dc956dc822b5d8f698661b9eb1ef880786ff9043c16744d2a420e99e9bb"


def _scan(name: str, text: str) -> None:
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", text):
        raise Rejected(f"Unexpected control characters in {name}")
    for reason, pattern in RULES.items():
        for match in re.finditer(pattern, text, re.I):
            if (
                reason == "UUID"
                and name == "tests/test_meko.py"
                and sha(match[0].encode()) == MOCK_UUID_DIGEST
            ):
                continue
            line = text.count("\n", 0, match.start()) + 1
            raise Rejected(f"{reason} in {name}, line {line}")
    if name == ".env.example":
        values = [s.strip() for s in text.splitlines() if s.strip() and not s.strip().startswith("#")]
        if sorted(values) != ["MEKO_API_KEY=", "MEKO_DATAPACK_ID="]:
            raise Rejected("Environment example must contain only empty placeholders")


def _png(data: bytes) -> bytes:
    """Accept non-interlaced RGB(A) screenshots. Retain pixels, discard metadata."""
    error = Rejected("Invalid screenshot (expected 8-bit non-interlaced RGB or RGBA PNG)")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise error
    pos = 8
    out = bytearray(data[:pos])
    compressed = bytearray()
    size = 0
    while pos + 12 <= len(data):
        n, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + n
        if end > len(data) or binascii.crc32(data[pos + 4 : end - 4]) != int.from_bytes(
            data[end - 4 : end], "big"
        ):
            raise error
        if kind == b"IHDR":
            if pos != 8 or n != 13:
                raise error
            w, h, depth, color, cmp, filt, interlace = struct.unpack_from(">IIBBBBB", data, pos + 8)
            if not 1 <= w * h <= 8_000_000 or not (depth == 8 and color in (2, 6)):
                raise error
            if cmp or filt or interlace:
                raise error
            size = ((3 if color == 2 else 4) * w + 1) * h
        elif not size:
            raise error
        elif kind == b"IDAT":
            compressed.extend(data[pos + 8 : end - 4])
        elif kind == b"IEND":
            if n or end != len(data):
                raise error
            decoder = zlib.decompressobj()
            try:
                decoded = decoder.decompress(compressed, size + 1)
            except zlib.error:
                raise error from None
            if (
                len(decoded) != size
                or not decoder.eof
                or decoder.unused_data
                or any(decoded[i] > 4 for i in range(0, size, size // h))
            ):
                raise error
            return bytes(out) + data[pos:end]
        elif kind[0] & 32:
            pos = end  # Ancillary chunks can contain EXIF, free text, timestamps, etc.
            continue
        else:
            raise error
        out.extend(data[pos:end])
        pos = end
    raise error


def _clean(name: str, data: bytes) -> bytes:
    if (not data and not name.endswith("/__init__.py")) or len(data) > MAX_FILE:
        raise Rejected(f"Missing content or excessive size in {name}")
    if name.endswith(".png"):
        return _png(data)
    if name.endswith(".woff2"):
        if sha(data) != FONTS.get(name.removeprefix(ASSETS).partition("-")[0]):
            raise Rejected("Unknown font file")
        return data
    data = data.replace(b"\r\n", b"\n")
    if name == NOTICES:
        if sha(data) != NOTICES_HASH:
            raise Rejected("Missing or unapproved third-party license text")
        return data
    if name in APPROVED and sha(data) != APPROVED[name]:
        raise Rejected(f"Public file needs review and a new digest for {name}")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise Rejected(f"Expected UTF-8 in {name}") from None
    _scan(name, text)
    if name.endswith(".py"):
        try:
            compile(data, name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError, RecursionError):
            raise Rejected(f"Invalid Python source in {name}") from None
    if name.endswith(".json"):
        try:
            json.loads(text)
        except (ValueError, RecursionError):
            raise Rejected(f"Invalid JSON in {name}") from None
    if name.endswith(".md") and not text.strip():
        raise Rejected(f"Empty documentation in {name}")
    if name.endswith((".js", ".css")) and "sourceMappingURL=" in text:
        raise Rejected("Unexpected source map")
    return data


def _expected() -> set[str]:
    return (
        {f"{folder}/{name}" for folder, names in SOURCES.items() for name in names}
        | set(APPROVED)
        | PENDING
        | set(ATTRS)
        | {NOTICES, ".env.example", "web/index.html", "web/tsconfig.json", "web/vite.config.ts"}
    )


def _inventory(root: Path) -> set[str]:
    names = _expected() | EXTENSIONS
    for folder in (*SOURCES, "docs/jury", ASSETS.rstrip("/")):
        p = _path(root, folder, directory=True)
        if p is None:
            continue  # Missing required files are reported together.
        for path in p.iterdir():
            if folder in ("relay", "tools", "tests") and path.name == "__pycache__":
                continue
            entry = folder + "/" + path.name
            if entry == ASSETS.rstrip("/"):
                continue
            if entry.startswith(ASSETS) and ASSET.fullmatch(path.name):
                names.add(entry)
            elif entry not in names:
                raise Rejected(f"Unexpected entry in {folder} (not opened)")
    return names


def _check_names(names: set[str], rehearsal: bool) -> tuple[str, ...]:
    expected = _expected()
    extra = names - expected - EXTENSIONS
    if any(not name.startswith(ASSETS) or not ASSET.fullmatch(name[len(ASSETS) :]) for name in extra):
        raise Rejected("Unexpected archive entry")
    kinds = [name[len(ASSETS) :].split("-")[0] + Path(name).suffix for name in extra]
    if sorted(kinds) != ["index.css", "index.js", "inter.woff2", "manrope.woff2"]:
        raise Rejected("Missing, duplicate or stale web assets")
    missing = tuple(sorted(expected - names))
    if missing and (not rehearsal or not set(missing) <= PENDING):
        raise Rejected("Missing required public files\n" + "\n".join(missing))
    return missing


def _check_web(files: dict[str, bytes]) -> None:
    if files["web/dist/relay.svg"] != files["web/public/relay.svg"]:
        raise Rejected("Built icon differs from source")
    assets = {"/" + name.removeprefix("web/dist/") for name in files if name.startswith(ASSETS)}
    page = files["web/dist/index.html"].decode()
    refs = set(re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", page, re.I))
    if refs != {a for a in assets if not a.endswith(".woff2")} | {"/relay.svg"}:
        raise Rejected("Unexpected or missing references in the built HTML")
    css = next(files["web/dist" + url].decode() for url in assets if url.endswith(".css"))
    if (
        set(re.findall(r"""url\(\s*["']?([^)"'\s]+)["']?\s*\)""", css))
        != {a for a in assets if a.endswith(".woff2")}
        or "@import" in css
    ):
        raise Rejected("Unexpected or missing built CSS references")
    locked = json.loads(files["web/package-lock.json"])["packages"]
    if any(locked.get("node_modules/" + pkg, {}).get("version") != v for pkg, v in LICENSES.items()):
        raise Rejected("Third-party license inventory does not match lockfile")


@dataclass(frozen=True)
class Bundle:
    data: bytes
    count: int
    missing: tuple[str, ...]

    @property
    def digest(self) -> str:
        return sha(self.data)


def _encode(files: dict[str, bytes], rehearsal: bool) -> Bundle:
    missing = _check_names(set(files), rehearsal)
    if any(files[name] != value for name, value in ATTRS.items()):
        raise Rejected("Incorrect public Git configuration")
    checked = {name: _clean(name, data) for name, data in files.items()}
    _check_web(checked)
    checked[MANIFEST] = "".join(f"{sha(checked[name])}  {name}\n" for name in sorted(checked)).encode(
        "ascii"
    )
    buffer = io.BytesIO()
    # ZIP_STORED removes compressor-version differences. ZipInfo's default date
    # is 1980-01-01, independent of the build directory, time and file metadata.
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.comment = b"relay-rehearsal-v1" if rehearsal else b"relay-public-v1"
        for name in sorted(checked):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, checked[name])
    if buffer.tell() > MAX_ZIP:
        raise Rejected("Archive size limit exceeded")
    return Bundle(buffer.getvalue(), len(checked), missing)


def build(root: Path = ROOT, *, rehearsal: bool = False) -> Bundle:
    """Build in memory. File selection never depends on git state or environment variables."""
    files = dict(ATTRS)
    for name in sorted(_inventory(root) - files.keys() - {NOTICES}):
        data = _read(root, name)
        if data is not None:
            files[name] = data
    _check_names(set(files) | {NOTICES}, rehearsal)
    files[NOTICES] = _notices(root)
    return _encode(files, rehearsal)


def verify(data: bytes, *, rehearsal: bool = False) -> Bundle:
    """Validate without extracting or executing submitted files."""
    if len(data) > MAX_ZIP:
        raise Rejected("Archive size limit exceeded")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if len(entries) != len(names) or MANIFEST not in names:
                raise Rejected("Duplicate entry or missing manifest")
            _check_names(names - {MANIFEST}, rehearsal)
            if (
                any(
                    entry.filename != entry.orig_filename
                    or entry.extra
                    or entry.comment
                    or entry.flag_bits
                    or entry.external_attr != (stat.S_IFREG | 0o644) << 16
                    or entry.compress_type != zipfile.ZIP_STORED
                    or entry.file_size > MAX_FILE
                    or entry.compress_size != entry.file_size
                    for entry in entries
                )
                or sum(entry.file_size for entry in entries) > MAX_ZIP
            ):
                raise Rejected("Invalid archive metadata")
            files = {name: archive.read(name) for name in names - {MANIFEST}}
    except (zipfile.BadZipFile, NotImplementedError, UnicodeError, EOFError, struct.error):
        raise Rejected("Invalid ZIP file") from None
    expected = _encode(files, rehearsal)
    # Also rejects forged checksums, extra bytes, duplicate central directories,
    # symlink metadata, reordered entries and rehearsal packages in strict mode.
    if data != expected.data:
        raise Rejected("Archive differs from canonical public content or release mode")
    return expected


def _zip_path(path: Path) -> None:
    if path.suffix.lower() != ".zip" or set(p.lower() for p in path.absolute().parts) & {
        ".local",
        ".git",
        ".env",
        "sealed",
        "node_modules",
    }:
        raise Rejected("Use a separate public ZIP path")
    for p in reversed(path.absolute().parents):
        info = p.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Rejected("Links are not allowed for ZIP paths")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="validate public inputs without writing (default)"
    )
    mode.add_argument("--out", type=Path, help="write a new .zip file, never overwrite")
    mode.add_argument("--verify", type=Path, help="verify an existing .zip file without extracting it")
    parser.add_argument(
        "--rehearsal",
        action="store_true",
        help="allow only missing final jury materials and launchers, mark output as a rehearsal",
    )
    args = parser.parse_args(argv)
    try:
        if args.verify:
            _zip_path(args.verify)
            info = args.verify.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > MAX_ZIP
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise Rejected("Invalid ZIP input")
            bundle = verify(args.verify.read_bytes(), rehearsal=args.rehearsal)
        else:
            bundle = build(rehearsal=args.rehearsal)
            if args.out:
                _zip_path(args.out)
                with args.out.open("xb") as target:
                    target.write(bundle.data)
    except Rejected as exc:
        print(f"Rejected. {exc}", file=sys.stderr)
        return 1
    except FileExistsError:
        print("Rejected. Output already exists.", file=sys.stderr)
        return 1
    except OSError:
        print("Rejected. Could not access a required file.", file=sys.stderr)
        return 1
    print("REHEARSAL ONLY" if args.rehearsal else "PUBLIC CHECK PASSED")
    print(f"{bundle.count} files, {len(bundle.data)} bytes, SHA-256 {bundle.digest}")
    for name in bundle.missing:
        print(f"Pending {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
