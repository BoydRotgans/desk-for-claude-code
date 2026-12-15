#!/usr/bin/env python3
"""Packs the plugin, with the current desk.py and desk.html, for the VS Code Marketplace and Open VSX.

    python3 desk-vscode/build.py              packs dist/*.vsix, one per Mac (Apple silicon and Intel)
    code --install-extension desk-vscode/dist/desk-for-claude-code-darwin-arm64-<version>.vsix

    python3 desk-vscode/build.py publish      packs, then publishes to both stores

Publishing needs two tokens in the environment: VSCE_PAT for the VS Code Marketplace and OVSX_PAT for Open VSX.
"""
import json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIST = os.path.join(HERE, "dist")
STAGE = os.path.join(DIST, "stage")
TARGETS = ["darwin-arm64", "darwin-x64"]  # macOS only for now: desk.py opens things with `open`
SKIP = {"build.py", "art", "images", "dist", ".DS_Store", "__pycache__"}

with open(os.path.join(HERE, "package.json")) as f:
    about = json.load(f)
version = about["version"]
with open(os.path.join(ROOT, "desk.py")) as f:
    if f'VERSION = "{version}"' not in f.read():
        raise SystemExit("Give desk.py and package.json the same version first.")
publishing = sys.argv[1:] == ["publish"]
if publishing:
    if about["publisher"] == "YOUR-PUBLISHER-ID":
        raise SystemExit('Put your publisher id in package.json first, as "publisher".')
    missing = [name for name in ("VSCE_PAT", "OVSX_PAT") if not os.environ.get(name)]
    if missing:
        raise SystemExit("Set " + " and ".join(missing) + " first.")

# Everything the extension needs, in one folder: the plugin's own files, and the page, the server, the license and the README from the repo.
shutil.rmtree(DIST, ignore_errors=True)
shutil.copytree(HERE, STAGE, ignore=lambda folder, names: [n for n in names if n in SKIP or n.endswith(".vsix")])
for name in ("desk.py", "desk.html", "LICENSE", "README.md"):
    shutil.copy2(os.path.join(ROOT, name), STAGE)

packs = []
for target in TARGETS:
    pack = os.path.join(DIST, f"{about['name']}-{target}-{version}.vsix")
    subprocess.run(["npx", "-y", "@vscode/vsce@4", "package", "--target", target, "--out", pack,
                    "--no-dependencies"], cwd=STAGE, check=True)
    packs.append(pack)
shutil.rmtree(STAGE)
print("Built", *packs, sep="\n  ")

if publishing:
    for pack in packs:
        subprocess.run(["npx", "-y", "@vscode/vsce@4", "publish", "--packagePath", pack, "--no-dependencies"], check=True)
        subprocess.run(["npx", "-y", "ovsx@1", "publish", pack], check=True)
    print(f"Published {about['publisher']}.{about['name']} {version} to the VS Code Marketplace and Open VSX.")
