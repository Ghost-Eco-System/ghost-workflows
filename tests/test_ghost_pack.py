"""Tests of scripts/ghost_pack.py (standard library only: python -m unittest)."""
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ghost_pack as gp  # noqa: E402

REPO = "Ghost-Parking-Manager/ghost-parking-radar-hardware"


class PackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.out = os.path.join(self.root, "dist")
        self.src = {
            "schema": gp.SOURCE,
            "product": "ghost-parking-radar",
            "hardware_revision": "v2",
            "files": {
                "bom": ["pack/bom.csv"],
                "procedure": [f"pack/procedure.{x}.md" for x in ("en", "fr", "ar")],
                "drawings": ["docs/pcb.png"],
                "enclosure": ["mechanical/enclosure.stl"],
                "label": ["pack/label.md"],
            },
        }
        self.compat = {
            "schema": gp.COMPAT,
            "product": "ghost-parking-radar",
            "device_type": "01",
            "updated": "2026-12-02",
            "revisions": [
                {
                    "revision": "v2",
                    "status": "active",
                    "mcu": "atmega328p",
                    "builds": ["nano"],
                    "firmware": {"min": "0.6.0", "below": "1.0.0"},
                }
            ],
        }
        for files in self.src["files"].values():
            for f in files:
                self.put(f, "x")
        self.bom("Nano v3")

    def put(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def bom(self, approved, quantity="1"):
        self.put(
            "pack/bom.csv",
            f"designator,quantity,part,approved_part\nA1,{quantity},Nano,{approved}\n",
        )

    def build(self, tag="v2.0.0"):
        self.put("pack/pack.json", json.dumps(self.src))
        self.put("compatibility.json", json.dumps(self.compat))
        return gp.build(self.root, self.out, tag, REPO, "c" * 40)

    def refused(self, pattern, tag="v2.0.0"):
        with self.assertRaisesRegex(gp.PackError, pattern):
            self.build(tag)

    def test_full_pack(self):
        files, pre = self.build()
        self.assertFalse(pre)
        self.assertEqual(
            [os.path.basename(f) for f in files],
            [
                "ghost-parking-radar-v2-pack-2.0.0.zip",
                "ghost-parking-radar-v2-pack-2.0.0.json",
                "compatibility.json",
            ],
        )
        with zipfile.ZipFile(files[0]) as z:
            m = json.loads(z.read("manifest.json"))
            self.assertEqual(
                set(z.namelist()), {f["path"] for f in m["files"]} | {"manifest.json"}
            )
            self.assertEqual(m["missing"], [])
            self.assertEqual(m["source"]["repo"], REPO)

    def test_same_files_same_zip(self):
        def zipped():
            with open(self.build()[0][0], "rb") as f:
                return f.read()

        self.assertEqual(zipped(), zipped())

    def test_design_and_fabrication_files_refused(self):
        for rel in (
            "kicad/board.kicad_pcb",
            "kicad/view.png",
            "m/box.f3z",
            "e/board.step",
            "f/gerber.zip",
            "f/x-positions.csv",
            "f/board-netlist.csv",
            "../secret.md",
            "/etc/x.md",
        ):
            with self.subTest(rel):
                if not rel.startswith((".", "/")):
                    self.put(rel, "x")
                self.src["files"]["drawings"] = [rel]
                self.refused("design source|fabrication|outside")

    def test_lfs_pointer_empty_and_absent_refused(self):
        self.put("docs/pcb.png", "version https://git-lfs.github.com/spec/v1\n")
        self.refused("LFS")
        self.put("docs/pcb.png", "")
        self.refused("empty")
        self.src["files"]["drawings"] = ["docs/none.png"]
        self.refused("none.png")

    def test_incomplete_only_as_candidate(self):
        self.bom("")
        del self.src["files"]["enclosure"]
        self.src["files"]["procedure"].pop()
        self.refused("enclosure")
        files, pre = self.build("v2.0.0-rc1")
        self.assertTrue(pre)
        with open(files[1], encoding="utf-8") as f:
            self.assertEqual(
                set(json.load(f)["missing"]),
                {"approved part of A1", "enclosure", "procedure in ar"},
            )

    def test_bad_input(self):
        self.refused("tag", "2.0")
        self.bom("x", "0")
        self.refused("quantity")
        self.bom("x")
        self.put("pack/bom.csv", "a,b\n1,2\n")
        self.refused("columns")

    def test_compat_checked(self):
        self.compat["revisions"][0]["status"] = "lab"
        self.refused("active")
        self.compat["revisions"][0]["status"] = "active"
        self.compat["product"] = "other"
        self.refused("compatibility")
        self.compat["product"] = "ghost-parking-radar"
        self.compat["revisions"][0]["firmware"]["min"] = "0.6"
        self.refused("revision v2")


if __name__ == "__main__":
    unittest.main()
