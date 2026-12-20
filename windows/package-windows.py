"""Build a Windows setup archive from pinned official assets and project sources."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory, gettempdir
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KIT_FILES = (
    "browser_probe.py", "chrome-bridge.py", "chrome-policy.py", "desktop_backend.py",
    "desktop_models.py", "global_whitelist.py", "host-setup.py", "hud.py", "hud_environment.py",
    "hud_style.py", "hud_overview.py", "orbit.png", "core_http.py", "install-desktop.py", "na-hud.pyw", "na-monitor.pyw", "prepare-stock.mjs",
    "render-stock.mjs", "routing.js", "startup_recovery.py", "stock.mjs", "verge-hud.bat",
    "whitelist.txt",
)


def cached_asset(asset, cache):
    name = asset["url"].rsplit("/", 1)[-1]
    destination = cache / ("clash-environment-" + name)
    algorithm = "sha256" if "sha256" in asset else "sha512"

    def verify(path):
        with path.open("rb") as source:
            found = hashlib.file_digest(source, algorithm)
        actual = found.hexdigest() if algorithm == "sha256" else base64.b64encode(found.digest()).decode()
        if actual != asset[algorithm]:
            raise ValueError(f"Unexpected download digest for {name}")

    if not destination.is_file():
        request = urllib.request.Request(asset["url"], headers={"User-Agent": "Clash-Environment-Packager"})
        with TemporaryDirectory(dir=cache) as folder:
            pending = Path(folder) / name
            with urllib.request.urlopen(request, timeout=90) as response, pending.open("wb") as output:
                shutil.copyfileobj(response, output)
            verify(pending)
            os.replace(pending, destination)
    else:
        verify(destination)
    return destination


def build(destination, cache):
    dependencies = json.loads((HERE / "dependencies.json").read_text(encoding="utf-8"))
    downloads = {name: cached_asset(asset, cache) for name, asset in dependencies.items()}
    with TemporaryDirectory(dir=destination.parent) as folder:
        pending = Path(folder) / destination.name
        with ZipFile(pending, "w", ZIP_DEFLATED, compresslevel=4) as archive:
            for name in ("Install.cmd", "Versions.cmd", "setup.ps1", "windows_setup.py", "dependencies.json"):
                archive.write(HERE / name, name)
            archive.writestr("开始使用.txt", (HERE / "README.md").read_text(encoding="utf-8").encode("utf-8-sig"))
            archive.write(ROOT / "LICENSE", "LICENSE")
            guide = ROOT / "environment-policy"
            for name in KIT_FILES:
                archive.write(guide / name, f"environment-policy/{name}")
            for file in sorted((guide / "monitor").rglob("*")):
                if file.is_file() and file.suffix in {".py", ".toml"}:
                    archive.write(file, file.relative_to(ROOT).as_posix())
            for name in ("verge", "python"):
                archive.write(downloads[name], "vendor/" + dependencies[name]["installFile"])
            with ZipFile(downloads["node"]) as node:
                prefix = dependencies["node"]["prefix"]
                for name in ("node.exe", "LICENSE"):
                    with node.open(f"{prefix}/{name}") as source, archive.open(f"vendor/node/{name}", "w") as output:
                        shutil.copyfileobj(source, output)
            with tarfile.open(downloads["yaml"], "r:gz") as yaml:
                for name in ("package.json", "dist/js-yaml.mjs", "LICENSE"):
                    source = yaml.extractfile(f"package/{name}")
                    if source is None:
                        raise ValueError(f"npm archive is missing {name}")
                    with source:
                        archive.writestr(f"node_modules/js-yaml/{name}", source.read())
        os.replace(pending, destination)
    with destination.open("rb") as result:
        sha = hashlib.file_digest(result, "sha256").hexdigest()
    destination.with_suffix(destination.suffix + ".sha256").write_text(
        f"{sha}  {destination.name}\n", encoding="ascii",
    )
    print(f"{destination}  SHA-256 {sha}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=Path(gettempdir()))
    args = parser.parse_args()
    build(args.output.absolute(), args.cache)
