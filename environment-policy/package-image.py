import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory
import urllib.request


BASE = "sha256:d8d97e479cdc64f052f81f129362168717c59783ade8dcc1abd22e1cca8dbd7c"
ORIGIN = "https://registry-1.docker.io/v2/library/node/"
IMAGE = "clash-verge-environment:0.4.2"
KIT = (
    "cli.mjs", "routing.js", "whitelist.txt", "stock.mjs", "prepare-stock.mjs",
    "render-stock.mjs", "chrome-bridge.py", "chrome-policy.py", "host-setup.py",
    "global_whitelist.py", "desktop_backend.py", "desktop_models.py", "browser_probe.py",
    "hud.py", "hud_style.py", "hud_overview.py", "orbit.png", "core_http.py", "hud_environment.py",
    "install-desktop.py", "na-hud.pyw", "na-monitor.pyw", "verge-hud.bat", "startup_recovery.py", "README.md",
)


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def write_checked(response, destination, expected):
    actual = hashlib.sha256()
    with destination.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            actual.update(chunk)
            output.write(chunk)
    if "sha256:" + actual.hexdigest() != expected:
        raise ValueError("Digest mismatch for " + expected)


def get(path, token, accept=None):
    request = urllib.request.Request(ORIGIN + path)
    request.add_unredirected_header("Authorization", "Bearer " + token)
    if accept:
        request.add_header("Accept", accept)
    return urllib.request.urlopen(request, timeout=60)


def add_bytes(archive, name, data):
    item = tarfile.TarInfo(name)
    item.size = len(data)
    item.mode = 0o644
    archive.addfile(item, io.BytesIO(data))


def to_json(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True).encode()


def package(destination, work, cached_base=None):
    # The image contains code and sample rules only. Profile input is mounted at run time.
    here = Path(__file__).resolve().parent
    yaml = here.parent / "node_modules" / "js-yaml"
    metadata = json.loads((yaml / "package.json").read_text(encoding="utf-8"))
    if metadata["version"] != "5.4.2":
        raise ValueError("Run the locked pnpm install before packaging")
    with urllib.request.urlopen(
        "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/node:pull", timeout=35
    ) as response:
        token = json.load(response)["token"]
    with get("manifests/" + BASE, token, "application/vnd.oci.image.manifest.v1+json") as response:
        manifest_bytes = response.read()
    if digest(manifest_bytes) != BASE:
        raise ValueError("Base manifest did not match the pinned digest")
    manifest = json.loads(manifest_bytes)

    with get("blobs/" + manifest["config"]["digest"], token) as response:
        base_bytes = response.read()
    if digest(base_bytes) != manifest["config"]["digest"]:
        raise ValueError("Base configuration digest mismatch")
    base = json.loads(base_bytes)
    if base["architecture"] != "amd64" or base["os"] != "linux":
        raise ValueError("Unexpected platform")

    layers = []
    with (tarfile.open(cached_base, "r") if cached_base else io.BytesIO()) as local:
        cached_paths = json.load(local.extractfile("manifest.json"))[0]["Layers"] if cached_base else []
        for index, (layer, diff) in enumerate(zip(manifest["layers"], base["rootfs"]["diff_ids"], strict=True)):
            compressed = work / f"{index}.gz"
            uncompressed = work / f"{index}.tar"
            if cached_base:
                with local.extractfile(cached_paths[index]) as stream:
                    write_checked(stream, uncompressed, diff)
            else:
                with get("blobs/" + layer["digest"], token) as response:
                    write_checked(response, compressed, layer["digest"])
                with gzip.open(compressed, "rb") as stream:
                    write_checked(stream, uncompressed, diff)
            layers.append((uncompressed, diff))
            print(f"Verified base layer {index + 1}")

    app = work / "app.tar"
    with tarfile.open(app, "w") as archive:
        for name in KIT:
            add_bytes(archive, "app/" + name, (here / name).read_bytes())
        for file in sorted((here / "monitor").rglob("*")):
            if file.is_file() and file.suffix in {".py", ".toml"}:
                add_bytes(archive, "app/" + file.relative_to(here).as_posix(), file.read_bytes())
        add_bytes(archive, "app/LICENSE", (here.parent / "LICENSE").read_bytes())
        add_bytes(archive, "app/node_modules/js-yaml/package.json", (yaml / "package.json").read_bytes())
        add_bytes(archive, "app/node_modules/js-yaml/dist/js-yaml.mjs", (yaml / "dist/js-yaml.mjs").read_bytes())
        add_bytes(archive, "app/node_modules/js-yaml/LICENSE", (yaml / "LICENSE").read_bytes())
    layers.append((app, digest(app.read_bytes())))
    base["rootfs"]["diff_ids"] = [layer for _, layer in layers]
    base["history"].append({"created_by": "COPY verified environment policy and starter whitelist /app"})
    base["config"].update(
        Entrypoint=["node", "/app/cli.mjs"], Cmd=[], WorkingDir="/app", User="1000:1000",
        Labels={"org.opencontainers.image.title": "Clash Verge environment policy"},
    )
    config = to_json(base)
    config_path = digest(config).split(":")[1] + ".json"
    paths = [sha.split(":")[1] + "/layer.tar" for _, sha in layers]
    with tarfile.open(destination, "w") as archive:
        add_bytes(archive, config_path, config)
        add_bytes(archive, "manifest.json", to_json([{"Config": config_path, "RepoTags": [IMAGE], "Layers": paths}]))
        for (file, _), path in zip(layers, paths, strict=True):
            archive.add(file, arcname=path, recursive=False)
    print(f"Packaged {IMAGE} for linux/amd64")


def main():
    parser = argparse.ArgumentParser(description="Create a docker load archive without a Docker daemon.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--base-archive", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="verge-policy-docker-") as folder:
        work = Path(folder)
        staging = work / "image.tar"
        package(staging, work, args.base_archive)
        shutil.move(staging, args.output)


if __name__ == "__main__":
    main()
