#!/usr/bin/env python3
"""Inject a Windows portable runtime into a built N.E.K.O plugin package."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def payload_hash(entries: list[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    for canonical, data in sorted(entries, key=lambda item: item[0]):
        digest.update(canonical.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


def update_metadata_hash(text: str, digest: str) -> str:
    lines = text.splitlines(keepends=True)
    in_payload = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_payload = stripped == "[payload]"
        elif in_payload and re.match(r"^hash\s*=", stripped):
            lines[index] = re.sub(r'(".*")', f'"{digest}"', line, count=1)
            return "".join(lines)
    raise SystemExit("package metadata has no [payload] hash")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--portable-zip", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    with zipfile.ZipFile(args.package) as package:
        plugin_roots = sorted({
            name.split("/")[2]
            for name in package.namelist()
            if name.startswith("payload/plugins/") and len(name.split("/")) > 2
        })
    if len(plugin_roots) != 1:
        raise SystemExit(f"expected exactly one plugin directory, found {plugin_roots}")
    prefix = f"payload/plugins/{plugin_roots[0]}/runtime/windows/"
    payload_entries: list[tuple[str, bytes]] = []

    def add_payload(name: str, data: bytes) -> None:
        path = PurePosixPath(name)
        if len(path.parts) < 2 or path.parts[0] != "payload":
            return
        relative = PurePosixPath(*path.parts[1:]).as_posix()
        canonical = unicodedata.normalize("NFC", relative)
        payload_entries.append((canonical, data))

    with zipfile.ZipFile(args.package) as package, zipfile.ZipFile(args.portable_zip) as runtime:
        runtime_names = [
            name
            for name in runtime.namelist()
            if not name.endswith("/") and "/Assets/ShaderCache/" not in f"/{name}"
        ]
        if not runtime_names:
            raise SystemExit("portable runtime is empty")
        longest = max(runtime_names, key=len)
        if len(longest) > 140:
            raise SystemExit(f"runtime path is too long for Windows MAX_PATH: {longest}")
        roots = {name.split("/", 1)[0] for name in runtime_names}
        archive_root = next(iter(roots)) + "/" if len(roots) == 1 else ""
        metadata_name = "metadata.toml"
        metadata = package.read(metadata_name).decode("utf-8")
        for info in package.infolist():
            data = package.read(info.filename)
            if info.filename.startswith("payload/") and not info.filename.endswith("/"):
                add_payload(info.filename, data)
        for name in runtime_names:
            relative = name[len(archive_root):] if archive_root else name
            add_payload(prefix + relative, runtime.read(name))
        manifest = json.dumps({
            "platform": "windows",
            "source": args.portable_zip.name,
            "sha256": sha256(args.portable_zip),
            "files": len(runtime_names),
        }, indent=2).encode("utf-8")
        add_payload(prefix + "manifest.json", manifest)
        metadata = update_metadata_hash(metadata, payload_hash(payload_entries))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for info in package.infolist():
                if info.filename.startswith(prefix):
                    continue
                if info.filename == metadata_name:
                    output.writestr(info, metadata.encode("utf-8"))
                else:
                    output.writestr(info, package.read(info.filename))
            for name in runtime_names:
                relative = name[len(archive_root):] if archive_root else name
                output.writestr(prefix + relative, runtime.read(name))
            output.writestr(prefix + "manifest.json", manifest)

    with zipfile.ZipFile(args.output) as output:
        names = output.namelist()
        if prefix + "NekoControlCenter.exe" not in names:
            raise SystemExit("bundled runtime is missing NekoControlCenter.exe")
        if len(names) != len(set(names)):
            raise SystemExit("package contains duplicate entries")
    print(f"self-contained package: {args.output} ({args.output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
