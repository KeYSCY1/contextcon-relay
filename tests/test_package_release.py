"""Public bundle checks use a synthetic tree. No live services or installed npm packages."""

import binascii
import contextlib
import io
import json
import os
import struct
import unittest
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import package_release as pack


def png(note=b""):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", binascii.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + (chunk(b"tEXt", note) if note else b"")
        + chunk(b"IDAT", zlib.compress(bytes(4)))
        + chunk(b"IEND", b"")
    )


class PublicBundleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        assets = {
            "index-abcdefgh.js": b"console.log('public')",
            "index-abcd_123.css": (
                b"url(/assets/inter-latin-wght-normal-a1b2c3d4.woff2)"
                b"url(/assets/manrope-latin-wght-normal-d4c3b2a1.woff2)"
            ),
            "inter-latin-wght-normal-a1b2c3d4.woff2": b"mock-inter",
            "manrope-latin-wght-normal-d4c3b2a1.woff2": b"mock-manrope",
        }
        fonts = {k.partition("-")[0]: pack.sha(v) for k, v in assets.items() if k.endswith(".woff2")}
        self._patch("FONTS", fonts)
        for name, body in assets.items():
            self.write(pack.ASSETS + name, body)
        self.write("web/node_modules/mock/LICENSE", b"Public mock license\r\n")
        self._patch("LICENSES", {"mock": "1.0"})
        self._patch("NOTICES_HASH", pack.sha(pack._notices(self.root)))
        self.approved = {k: b"{}" for k in pack.APPROVED}
        self.approved["web/package-lock.json"] = json.dumps(
            {"packages": {"node_modules/mock": {"version": "1.0"}}}
        ).encode()
        self._patch("APPROVED", {k: pack.sha(v) for k, v in self.approved.items()})
        bodies = {
            **self.approved,
            "web/dist/index.html": (
                b'<link href="/relay.svg"><script src="/assets/index-abcdefgh.js"></script>'
                b'<link href="/assets/index-abcd_123.css">'
            ),
            ".env.example": b"MEKO_API_KEY=\nMEKO_DATAPACK_ID=\n",
        }
        for name in pack._expected() - set(pack.ATTRS) - {pack.NOTICES}:
            default = png(b"ignored-metadata") if name.endswith(".png") else b"{}\r\n"
            self.write(name, bodies.get(name, default))

    def _patch(self, key, value):
        cm = patch.object(pack, key, value)
        cm.start()
        self.addCleanup(cm.stop)

    def write(self, name, data):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)

    def test_reproducible_offline_rebuild_and_git_files(self):
        bundle = pack.build(self.root)
        self.assertEqual(bundle, pack.verify(bundle.data))
        self.assertNotIn(b"ignored-metadata", bundle.data)
        with zipfile.ZipFile(io.BytesIO(bundle.data)) as z:
            self.assertEqual(z.namelist(), sorted(z.namelist()))
            self.assertEqual(z.read("README.md"), b"{}\n")
            self.assertEqual(z.read("docs/jury/desk.png"), png())
            self.assertIn(b"Public mock license", z.read(pack.NOTICES))
            self.assertIn(b"!.env.example", z.read(".gitignore"))
            self.assertNotIn(b"dist", z.read(".gitignore"))
            self.assertFalse(any("node_modules" in name for name in z.namelist()))
            self.assertIn(b"  relay/engine.py\n", z.read(pack.MANIFEST))
            with TemporaryDirectory() as new:
                z.extractall(new)
                self.assertEqual(pack.build(Path(new)), bundle)
                (Path(new) / pack.NOTICES).write_bytes(b"Altered license")
                with self.assertRaisesRegex(pack.Rejected, "license"):
                    pack.build(Path(new))

    def test_rehearsal_is_visible_and_cannot_omit_code(self):
        (self.root / "README.md").unlink()
        with self.assertRaisesRegex(pack.Rejected, "README.md"):
            pack.build(self.root)
        draft = pack.build(self.root, rehearsal=True)
        self.assertEqual(draft.missing, ("README.md",))
        self.assertEqual(pack.verify(draft.data, rehearsal=True), draft)
        with self.assertRaises(pack.Rejected):
            pack.verify(draft.data)
        (self.root / "relay/engine.py").unlink()
        with self.assertRaisesRegex(pack.Rejected, "engine.py"):
            pack.build(self.root, rehearsal=True)

    def test_complete_draft_still_rejected_by_strict_verifier(self):
        draft = pack.build(self.root, rehearsal=True)
        with self.assertRaisesRegex(pack.Rejected, "release mode"):
            pack.verify(draft.data)

    def test_candidate_only_and_unlisted_entry_not_opened(self):
        self.write("ignored/secret.bin", b"unwanted")
        self.write("docs/agents/runs/arbitrary.json", b"unwanted")
        with patch.object(pack, "_read", wraps=pack._read) as read:
            bundle = pack.build(self.root)
            self.assertNotIn(b"unwanted", bundle.data)
            names = {call.args[1] for call in read.call_args_list}
            self.assertFalse(any("arbitrary" in name or "ignored" in name for name in names))
            self.write("web/dist/assets/leak.map", b"unwanted")
            with self.assertRaisesRegex(pack.Rejected, "Unexpected entry"):
                pack.build(self.root)
            self.assertFalse(any("leak" in call.args[1] for call in read.call_args_list))

    def test_linked_input_rejected_before_read(self):
        file = self.root / "README.md"
        file.unlink()
        try:
            os.link(self.root / "relay/engine.py", file)
        except OSError:
            self.skipTest("Hard links unavailable")
        with self.assertRaisesRegex(pack.Rejected, "Unsafe"):
            pack.build(self.root)

    def test_optional_sources_and_unknown_python(self):
        self.write("relay/intake.py", b"value = 1\n")
        bundle = pack.build(self.root)
        self.assertIn(b"  relay/intake.py\n", bundle.data)
        self.assertEqual(pack.verify(bundle.data), bundle)
        self.write("tools/extra.py", b"unreviewed")
        with self.assertRaisesRegex(pack.Rejected, "Unexpected entry"):
            pack.build(self.root, rehearsal=True)

    def test_python_checked_without_execution(self):
        pack._clean("relay/engine.py", b"raise AssertionError\n")
        with self.assertRaisesRegex(pack.Rejected, "Invalid Python"):
            pack._clean("relay/engine.py", b"def missing():\n")

    def test_forged_aggregate_license_and_font_rejected(self):
        for name in (
            "docs/agents/runs/holdout.json",
            "web/node_modules/mock/LICENSE",
            pack.ASSETS + "inter-latin-wght-normal-a1b2c3d4.woff2",
        ):
            with self.subTest(name=name):
                original = (self.root / name).read_bytes()
                self.write(name, original + b" ")
                with self.assertRaises(pack.Rejected):
                    pack.build(self.root, rehearsal=True)
                self.write(name, original)

    def test_stale_dist_rejected(self):
        self.write("web/dist/index.html", b'<script src="https://example.org/main.js"></script>')
        with self.assertRaisesRegex(pack.Rejected, "references"):
            pack.build(self.root)

    def test_no_sensitive_values_in_diagnostics(self):
        marker = "fictional" + "Credential" + "A" * 20
        probes = [
            "sk" + "-proj-" + marker,
            "Bear" + "er " + marker,
            "MEKO_API_" + "KEY=" + marker,
            "postgres" + "ql://guest:" + marker + "@example.org/db",
            "-----BEGIN " + "PRIVATE KEY-----" + marker,
            "D:" + "\\Users\\" + marker,
            "/home" + "/" + marker,
            "a" * 8 + "-" + ("b" * 4 + "-") * 3 + "c" * 12,
            "ops" + "@" + marker + ".org",
            json.dumps({"api_key": marker}),
            json.dumps({"account_id": marker}),
            json.dumps({"password": marker[:1]}),
            "a" * 32,
            "139" + "8" * 8,
        ]
        for i, probe in enumerate(probes):
            with self.subTest(case=i):
                with self.assertRaises(pack.Rejected) as err:
                    pack._clean("README.md", probe.encode())
                self.assertNotIn(marker, str(err.exception))
        self.write(".env.example", b"MEKO_API_KEY=x\nMEKO_DATAPACK_ID=\n")
        with self.assertRaises(pack.Rejected):
            pack.build(self.root, rehearsal=True)

    def test_invalid_screenshot(self):
        for candidate in (b"image", png() + b"trailer", png()[:-1], png().replace(b"IDAT", b"ADAT")):
            with self.assertRaises(pack.Rejected):
                pack._png(candidate)

    def test_zip_tampering_rejected_without_extraction(self):
        good = pack.build(self.root).data
        for bad in (good + b"extra", good[:-500], good.replace(b"console", b"changed")):
            with self.assertRaises(pack.Rejected):
                pack.verify(bad)
        for name in ("../README.md", "more.json", "/tmp" + "/file", "web/dist/assets/unexpected.bin"):
            stream = io.BytesIO(good)
            with zipfile.ZipFile(stream, "a") as z:
                z.writestr(name, b"unwanted")
            with patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("read before check")):
                with self.assertRaises(pack.Rejected):
                    pack.verify(stream.getvalue())

    def test_cli_no_clobber(self):
        target = self.root / "test.zip"
        bundle = pack.build(self.root)
        with (
            patch.object(pack, "build", return_value=bundle),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(pack.main(["--out", str(target)]), 0)
            self.assertEqual(pack.main(["--verify", str(target)]), 0)
            target.write_bytes(b"keep")
            self.assertEqual(pack.main(["--out", str(target)]), 1)
            self.assertEqual(target.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
