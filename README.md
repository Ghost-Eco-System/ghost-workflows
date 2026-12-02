# ghost-workflows

Reusable GitHub Actions workflows of the Ghost ecosystem: CI and signed releases of Ghost firmware (GOS RFC-0008, in the Ghost Extended Standard).

This repository is public because a reusable workflow can only be called from another organisation when it is public (GitHub Free). It holds no firmware code, no image and no secret.

## Workflows

| Workflow | Called on | Does |
|---|---|---|
| `firmware-ci.yml` | push, pull request | host tests (`pio test -e native`), build of each environment |
| `firmware-release.yml` | tag `vX.Y.Z` or `vX.Y.Z-rcN` | build, checks, manifests completed, Sigstore keyless signature, GitHub release (pre-release for `-rcN`) |
| `manufacturing-pack.yml` | tag of a hardware repo, pull request | manufacturing pack of a hardware revision: checks, zip and manifest, release in `<repo>-releases` (nothing published without `release-repo`) |

### In a firmware repo

`.github/workflows/ci.yml`:

```yaml
name: CI
on: [push, pull_request]
jobs:
  ci:
    uses: Ghost-Eco-System/ghost-workflows/.github/workflows/firmware-ci.yml@v1
    with:
      envs: nano
      libraries: ghost-field-core,ghost-field-arduino
      app-id: ${{ vars.GHOST_CI_APP_ID }}
    secrets:
      GHOST_CI_PRIVATE_KEY: ${{ secrets.GHOST_CI_PRIVATE_KEY }}
```

`.github/workflows/release.yml`:

```yaml
name: Release
on:
  push:
    tags: ['v*']
jobs:
  release:
    permissions:
      contents: write
      id-token: write
    uses: Ghost-Eco-System/ghost-workflows/.github/workflows/firmware-release.yml@v1
    with:
      envs: nano
      libraries: ghost-field-core,ghost-field-arduino
      app-id: ${{ vars.GHOST_CI_APP_ID }}
    secrets:
      GHOST_CI_PRIVATE_KEY: ${{ secrets.GHOST_CI_PRIVATE_KEY }}
```

`secrets: inherit` does not cross organisations: pass the secret by name, as above. The repo needs the variable `GHOST_CI_APP_ID` and the secret `GHOST_CI_PRIVATE_KEY` of the **Ghost CI** GitHub App (read-only access to the private libraries), and `scripts/firmware_dist.py` as a PlatformIO post script (it writes `firmware/`). ESP32 products declare `custom_fw_nvs_offset` in `platformio.ini`. When host tests use the local Ghost tree (`symlink://../../../core/ghost-eco-system/...`), set `local-core-tree: true`: the libraries of `platformio.ini` are cloned there at their pinned tags.

### Publishing to a release repository

To keep the code private from the people who flash, a firmware can publish its releases to `<repo>-releases` (same owner, no code in it): add

```yaml
      release-repo: ${{ github.repository }}-releases
      release-app-id: ${{ vars.GHOST_RELEASES_APP_ID }}
    secrets:
      GHOST_RELEASES_PRIVATE_KEY: ${{ secrets.GHOST_RELEASES_PRIVATE_KEY }}
```

The workflow refuses any other target. The release is written with a one-hour token of the releases App, limited to that repository; the signature still names the source repository, and the provisioning tool accepts the release from either place.

## Checks before a release (`scripts/ghost_release.py`)

- the tag equals the version of every manifest;
- no dirty build, and the commit of the tag;
- every part unchanged (size, SHA-256);
- AVR: the image ends below the bootloader;
- ESP32: the NVS partition, where the identity lives, is where the product declares it.

Then each manifest gets `source` (repo, tag, full commit) and, on ESP32, `nvs_offset`.

Tests: `python -m unittest discover -s tests`.

## Signature

Each manifest is signed with Sigstore keyless signing: the certificate names this workflow (`…/firmware-release.yml@refs/tags/v1`) and the source repository and tag. The bundle `<manifest>.sigstore.json` is attached to the release. The Ghost provisioning tool verifies it before any flash. The public Sigstore log records the repository name, tag, commit and time of each release; never the code or the images.

## Manufacturing packs (`scripts/ghost_pack.py`)

A hardware repo has `pack/pack.json` (`ghost-pack-source/1`: product, hardware revision, files by section: `bom`, `procedure`, `drawings`, `enclosure`, `label`) and `compatibility.json` (`ghost-compatibility/1`, read by the manufacturing app). The release holds one zip, its manifest `ghost-manufacturing-pack/1` (SHA-256 of every file) and `compatibility.json`.

- Only documents, pictures, BOMs and enclosure prints: design sources and fabrication files are refused.
- A full release has every section, the procedure in English, French and Arabic, and an approved part on every BOM line. A `-rcN` lists what is missing.
- Packs are not signed yet (no Sigstore bundle).

```yaml
jobs:
  pack:
    permissions:
      contents: read
    uses: Ghost-Eco-System/ghost-workflows/.github/workflows/manufacturing-pack.yml@v1
    with:
      release-repo: ${{ github.ref_type == 'tag' && format('{0}-releases', github.repository) || '' }}
      release-app-id: ${{ vars.GHOST_RELEASES_APP_ID }}
    secrets:
      GHOST_RELEASES_PRIVATE_KEY: ${{ secrets.GHOST_RELEASES_PRIVATE_KEY }}
```

## Versions

Callers use the moving tag `v1`. Changes that keep the inputs move `v1`; a breaking change makes `v2`.
