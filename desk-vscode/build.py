#!/usr/bin/env python3
"""Packs the plugin, with the current desk.py and desk.html, for the VS Code Marketplace and Open VSX.

    python3 desk-vscode/build.py              packs dist/*.vsix, one per system (macOS, Linux, Windows; ARM and Intel/AMD)
    code --install-extension desk-vscode/dist/desk-for-claude-code-darwin-arm64-<version>.vsix

Publishing happens on GitHub: publish a release tagged v<version>, and .github/workflows/publish.yml
packs it with this script and puts it in both stores.
"""
import json, os, shutil, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIST = os.path.join(HERE, "dist")
STAGE = os.path.join(DIST, "stage")
TARGETS = ["darwin-arm64", "darwin-x64", "linux-x64", "linux-arm64", "win32-x64", "win32-arm64"]
SKIP = {"build.py", "art", "images", "dist", ".DS_Store", "__pycache__"}

with open(os.path.join(HERE, "package.json"), encoding="utf-8") as f:
    about = json.load(f)
version = about["version"]
with open(os.path.join(ROOT, "desk.py"), encoding="utf-8") as f:
    if f'VERSION = "{version}"' not in f.read():
        raise SystemExit("Give desk.py and package.json the same version first.")

# Everything the extension needs, in one folder: the plugin's own files, and the page, the server, the license and the README from the repo.
shutil.rmtree(DIST, ignore_errors=True)
shutil.copytree(HERE, STAGE, ignore=lambda folder, names: [n for n in names if n in SKIP or n.endswith(".vsix")])
for name in ("desk.py", "desk.html", "LICENSE", "README.md"):
    shutil.copy2(os.path.join(ROOT, name), STAGE)

packs = []
for target in TARGETS:
    pack = os.path.join(DIST, f"{about['name']}-{target}-{version}.vsix")
    subprocess.run([shutil.which("npx") or "npx", "-y", "@vscode/vsce@4", "package", "--target", target, "--out", pack,
                    "--no-dependencies"], cwd=STAGE, check=True)
    packs.append(pack)
shutil.rmtree(STAGE)
print("Built", *packs, sep="\n  ")

