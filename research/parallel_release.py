"""Build a local HACS-layout package without renaming the source integration."""

import argparse
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "vedur_is"
DOMAIN = "vedur_is_parallel"
NAME = "Vedur.is Weather Sources"
BRAND_REVISION = "c7eae8fcae17215682db082fc357d66540cb37d6"
ASSET = f"{DOMAIN}.zip"


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def checkout(revision):
    prefix = f"custom_components/{LEGACY}"
    archived = git("archive", revision, "README.md", "hacs.json", prefix)
    with tarfile.open(fileobj=io.BytesIO(archived)) as archive:
        files = {
            member.name: archive.extractfile(member).read()
            for member in archive
            if member.isfile()
        }
    component = {
        path.removeprefix(prefix + "/"): data
        for path, data in files.items()
        if path.startswith(prefix + "/")
    }
    return component, files


def zip_files(path, files):
    with ZipFile(path, "x") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)


def build(output, ref):
    revision = git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    component, files = checkout(revision)
    manifest = json.loads(component["manifest.json"])
    old_domain = f'DOMAIN = "{LEGACY}"'.encode()
    if manifest["domain"] != LEGACY or component["const.py"].count(old_domain) != 1:
        raise ValueError("Unexpected source identity")
    version = manifest["version"]
    component["const.py"] = component["const.py"].replace(
        old_domain, f'DOMAIN = "{DOMAIN}"'.encode()
    )
    manifest.update(domain=DOMAIN, name=NAME)
    component["manifest.json"] = json_bytes(manifest)
    for name in ("strings.json", "translations/en.json"):
        translations = json.loads(component[name])
        translations["title"] = NAME
        component[name] = json_bytes(translations)
    prefix = f"custom_components/{LEGACY}/brand/"
    for name in ("icon.png", "dark_icon.png", "icon@2x.png", "dark_icon@2x.png"):
        component[f"brand/{name}"] = git("show", f"{BRAND_REVISION}:{prefix}{name}")

    hacs = json.loads(files["hacs.json"])
    hacs.update(name=NAME, zip_release=True, filename=ASSET)
    readme = (
        f"# {NAME}\n\n"
        f"Local side-by-side package, domain `{DOMAIN}`, source `{revision}`. "
        "It does not update or replace `vedur_is`.\n\n"
        "Manually extract the release asset into "
        f"`/config/custom_components/{DOMAIN}/` for a local install. "
        "This archive is not published to HACS.\n\n"
        "Independent, unofficial integration; not created, maintained, approved "
        "or endorsed by the Icelandic Meteorological Office. Contains the "
        f"project's original icons from `{BRAND_REVISION}`, not the IMO logo.\n"
    )
    output.mkdir(parents=True, exist_ok=False)
    zip_files(output / ASSET, component)
    zip_files(
        output / "hacs-repository.zip",
        {
            "README.md": readme.encode(),
            "hacs.json": json_bytes(hacs),
            **{
                f"custom_components/{DOMAIN}/{name}": data
                for name, data in component.items()
            },
        },
    )
    build_info = {
        "domain": DOMAIN,
        "version": version,
        "source_commit": revision,
        "brand_commit": BRAND_REVISION,
        "asset": ASSET,
        "sha256": hashlib.sha256((output / ASSET).read_bytes()).hexdigest(),
    }
    (output / "build.json").write_bytes(json_bytes(build_info))
    return build_info


def install(package, config):
    """Stage on the same filesystem, and publish only a new domain directory."""
    info = json.loads((package / "build.json").read_text())
    asset = package / ASSET
    if (
        info["domain"] != DOMAIN
        or info["asset"] != ASSET
        or info["sha256"] != hashlib.sha256(asset.read_bytes()).hexdigest()
    ):
        raise ValueError("Unexpected or damaged release asset")
    component = config / "custom_components"
    target = component / DOMAIN
    if not (component / LEGACY / "manifest.json").is_file() or target.exists():
        raise FileExistsError("Expected existing Vedur and no parallel installation")
    with tempfile.TemporaryDirectory(prefix=".vedur-parallel-", dir=config) as stage:
        payload = Path(stage) / DOMAIN
        with ZipFile(asset) as archive:
            for member in archive.infolist():
                path = PurePosixPath(member.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or path.suffix not in {".py", ".json", ".png", ".yaml"}
                ):
                    raise ValueError("Unexpected filename in release asset")
            archive.extractall(payload)
        manifest = json.loads((payload / "manifest.json").read_text())
        if manifest["domain"] != DOMAIN or manifest["version"] != info["version"]:
            raise ValueError("Release manifest does not match build identity")
        if target.exists():
            raise FileExistsError(target)
        os.rename(payload, target)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--install-config", type=Path)
    args = parser.parse_args()
    result = (
        install(args.output, args.install_config)
        if args.install_config
        else build(args.output, args.ref)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
