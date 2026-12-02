"""Manufacturing pack of a Ghost hardware revision (readiness program W5).

Reads `pack/pack.json` and `compatibility.json` of a hardware repository, checks them and writes
to the output folder: one zip with the files a workshop needs, its manifest
`ghost-manufacturing-pack/1` (SHA-256 of every file) and a copy of `compatibility.json`.

Only documents, pictures, BOMs and enclosure prints get in. Design sources (KiCad, Fusion, STEP)
and fabrication files (Gerber, drill, netlist, positions) are refused. A full release needs every
section and an approved part on every BOM line; a release candidate says what is missing.

Standard library only: python -m unittest discover -s tests
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import zipfile

SOURCE = "ghost-pack-source/1"
MANIFEST = "ghost-manufacturing-pack/1"
COMPAT = "ghost-compatibility/1"
SECTIONS = ("bom", "procedure", "drawings", "enclosure", "label")
LANGUAGES = ("en", "fr", "ar")
ALLOWED = {".csv", ".md", ".pdf", ".png", ".jpg", ".svg", ".stl", ".3mf"}
FORBIDDEN_WORDS = re.compile(r"gerber|netlist|positions|drill", re.I)
BOM_COLUMNS = {"designator", "quantity", "part", "approved_part"}
TAG = re.compile(r"^v(\d+\.\d+\.\d+)(-rc\d+)?$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
NAME = re.compile(r"^[a-z0-9][a-z0-9.-]*$")


class PackError(Exception):
    pass


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as err:
        raise PackError(f"{path}: {err}") from err


def safe_file(root, rel):
    """The bytes of @p rel, a plain file of an allowed kind inside @p root."""
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or ":" in norm or ".." in norm.split("/"):
        raise PackError(f"{rel}: outside the repository")
    path = os.path.join(root, *norm.split("/"))
    real_root = os.path.realpath(root)
    if os.path.realpath(path) != os.path.join(real_root, *norm.split("/")):
        raise PackError(f"{rel}: a link, or outside the repository")
    if os.path.splitext(norm)[1].lower() not in ALLOWED or norm.lower().startswith("kicad/"):
        raise PackError(f"{rel}: not a file of a manufacturing pack (design source or fabrication)")
    if FORBIDDEN_WORDS.search(os.path.basename(norm)):
        raise PackError(f"{rel}: a fabrication file")
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as err:
        raise PackError(f"{rel}: {err}") from err
    if data.startswith(b"version https://git-lfs"):
        raise PackError(f"{rel}: a Git LFS pointer, not the file (checkout with lfs)")
    if not data:
        raise PackError(f"{rel}: empty")
    return data


def check_bom(rel, data):
    """Designators of the lines without an approved part."""
    rows = list(csv.DictReader(data.decode("utf-8-sig").splitlines()))
    if not rows or not BOM_COLUMNS <= set(rows[0]):
        raise PackError(f"{rel}: columns {', '.join(sorted(BOM_COLUMNS))} expected")
    for r in rows:
        if not re.fullmatch(r"[1-9]\d*", (r["quantity"] or "").strip()):
            raise PackError(f"{rel}: {r['designator']}: quantity")
    return [r["designator"] for r in rows if not (r["approved_part"] or "").strip()]


def check_compat(doc, product, revision):
    if doc.get("schema") != COMPAT or doc.get("product") != product:
        raise PackError(f"compatibility.json: {COMPAT} of {product} expected")
    if not re.fullmatch(r"[0-9A-Fa-f]{2}", str(doc.get("device_type", ""))):
        raise PackError("compatibility.json: device_type")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(doc.get("updated", ""))):
        raise PackError("compatibility.json: updated YYYY-MM-DD")
    found = None
    for r in doc.get("revisions", []):
        fw = r.get("firmware", {})
        if (
            r.get("status") not in ("active", "lab", "retired")
            or not r.get("mcu")
            or not r.get("builds")
            or not VERSION.match(str(fw.get("min", "")))
            or not VERSION.match(str(fw.get("below", "")))
        ):
            raise PackError(f"compatibility.json: revision {r.get('revision')}")
        if r.get("revision") == revision:
            found = r
    if not found or found["status"] != "active":
        raise PackError(f"compatibility.json: {revision} is not an active revision")


def build(root, out, tag, repo, commit):
    """Writes the pack; returns (files, prerelease)."""
    m = TAG.match(tag)
    if not m:
        raise PackError(f"tag {tag}: vX.Y.Z or vX.Y.Z-rcN")
    prerelease = m.group(2) is not None
    src = read_json(os.path.join(root, "pack", "pack.json"))
    if src.get("schema") != SOURCE:
        raise PackError(f"pack/pack.json: schema {SOURCE} expected")
    product, revision = str(src.get("product", "")), str(src.get("hardware_revision", ""))
    if not NAME.match(product) or not NAME.match(revision):
        raise PackError("pack/pack.json: product and hardware_revision")
    compat = read_json(os.path.join(root, "compatibility.json"))
    check_compat(compat, product, revision)

    unknown = set(src.get("files", {})) - set(SECTIONS)
    if unknown:
        raise PackError(f"pack/pack.json: unknown section {', '.join(sorted(unknown))}")
    missing, entries, blobs = [], [], {}
    for section in SECTIONS:
        files = src.get("files", {}).get(section, [])
        if not files:
            missing.append(section)
        for rel in files:
            data = safe_file(root, rel)
            if section == "bom":
                missing += [f"approved part of {d}" for d in check_bom(rel, data)]
            name = f"{section}/{os.path.basename(rel)}"
            if name in blobs:
                raise PackError(f"{rel}: the same name twice in {section}")
            blobs[name] = data
            entries.append(
                {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
    langs = {os.path.basename(p).split(".")[-2] for p in src.get("files", {}).get("procedure", [])}
    missing += [f"procedure in {lang}" for lang in LANGUAGES if lang not in langs]
    if missing and not prerelease:
        raise PackError("a full release is complete; missing: " + ", ".join(missing))

    manifest = {
        "schema": MANIFEST,
        "product": product,
        "hardware_revision": revision,
        "version": tag[1:],
        "source": {"repo": repo, "tag": tag, "commit": commit},
        "missing": missing,
        "files": entries,
    }
    text = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, f"{product}-{revision}-pack-{tag[1:]}")
    with zipfile.ZipFile(base + ".zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted({**blobs, "manifest.json": text}.items()):
            z.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    with open(base + ".json", "wb") as f:
        f.write(text)
    compat_out = os.path.join(out, "compatibility.json")
    with open(compat_out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(compat, f, indent=2)
        f.write("\n")
    return [base + ".zip", base + ".json", compat_out], prerelease


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default=".")
    p.add_argument("--out", default="dist")
    p.add_argument("--tag", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--github-output")
    a = p.parse_args(argv)
    try:
        files, prerelease = build(a.root, a.out, a.tag, a.repo, a.commit)
    except PackError as err:
        print(f"::error::{err}")
        return 1
    print("\n".join(files))
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as f:
            f.write(f"files={' '.join(files)}\nprerelease={str(prerelease).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
