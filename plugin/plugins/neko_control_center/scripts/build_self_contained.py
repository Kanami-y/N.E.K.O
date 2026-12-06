#!/usr/bin/env python3
"""Inject a Windows portable runtime into a built N.E.K.O plugin package."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--portable-zip", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    prefix = "payload/plugins/neko_control_center/runtime/windows/"
    with zipfile.ZipFile(args.package) as package, zipfile.ZipFile(args.portable_zip) as runtime:
        runtime_names = [name for name in runtime.namelist() if not name.endswith("/")]
        if not runtime_names:
            raise SystemExit("portable runtime is empty")
        roots = {name.split("/", 1)[0] for name in runtime_names}
        archive_root = next(iter(roots)) + "/" if len(roots) == 1 else ""
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for info in package.infolist():
                if info.filename.startswith(prefix):
                    continue
                output.writestr(info, package.read(info.filename))
            for name in runtime_names:
                relative = name[len(archive_root):] if archive_root else name
                output.writestr(prefix + relative, runtime.read(name))
            manifest = {
                "platform": "windows",
                "source": args.portable_zip.name,
                "sha256": sha256(args.portable_zip),
                "files": len(runtime_names),
            }
            output.writestr(prefix + "manifest.json", json.dumps(manifest, indent=2))

    with zipfile.ZipFile(args.output) as output:
        names = output.namelist()
        if prefix + "NekoControlCenter.exe" not in names:
            raise SystemExit("bundled runtime is missing NekoControlCenter.exe")
        if len(names) != len(set(names)):
            raise SystemExit("package contains duplicate entries")
    print(f"self-contained package: {args.output} ({args.output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
