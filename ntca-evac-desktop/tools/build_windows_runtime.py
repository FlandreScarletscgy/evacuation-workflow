#!/usr/bin/env python3
"""Assemble a portable CPython/Tk runtime without running Windows installers."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PYTHON_VERSION = "3.12.10"
BASE_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/amd64"
COMPONENTS = {
    "core.msi": "0075fe3c252b2af487443a7fbf666c8055e2d111ce7a75de7df0a5d45efb8794",
    "exe.msi": "64bef9bfc893cce8c697020fd4564a4e62c7f06e8f4b8ac3c5dfec37bdc56458",
    "lib.msi": "699b862a3a0330114f8ddae9b92e394b4ee93341ba90e19710982cae62cd4079",
    "tcltk.msi": "55c96ffad69b1c834aa52e11b9ce41637a178ba6ad6607e83956044834276e2a",
}
REQUIRED_RUNTIME_PATHS = (
    "python.exe",
    "pythonw.exe",
    "python312.dll",
    "vcruntime140.dll",
    "DLLs/_tkinter.pyd",
    "DLLs/tcl86t.dll",
    "DLLs/tk86t.dll",
    "Lib/tkinter/__init__.py",
    "Lib/site-packages/jsonschema/__init__.py",
    "Lib/site-packages/numpy/__init__.py",
    "Lib/site-packages/pydantic/__init__.py",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "vendor" / "python")
    parser.add_argument("--wheels-dir", type=Path, default=ROOT / "vendor" / "wheels")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "runtime")
    args = parser.parse_args(argv)

    extractor = shutil.which("msiextract")
    if extractor is None:
        raise SystemExit("msiextract is required (Ubuntu package: msitools)")
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    component_paths = {
        name: _obtain_component(args.cache_dir, name, digest)
        for name, digest in COMPONENTS.items()
    }

    if args.output_dir.exists():
        shutil.rmtree(args.output_dir)
    args.output_dir.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="ntca-python-msi-") as temporary:
        temporary_root = Path(temporary)
        for name, source in component_paths.items():
            extracted = temporary_root / name.removesuffix(".msi")
            extracted.mkdir()
            subprocess.run(
                [extractor, "-C", str(extracted), str(source)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            _merge_tree(extracted, args.output_dir)

    site_packages = args.output_dir / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    wheel_records = []
    for wheel in sorted(args.wheels_dir.glob("*.whl")):
        with ZipFile(wheel) as archive:
            archive.extractall(site_packages)
        wheel_records.append({
            "file": wheel.name,
            "sha256": _sha256(wheel),
        })
    if not wheel_records:
        raise SystemExit(f"no wheels found in {args.wheels_dir}")

    missing = [
        relative for relative in REQUIRED_RUNTIME_PATHS
        if not (args.output_dir / relative).is_file()
    ]
    if missing:
        raise SystemExit(f"portable runtime is incomplete: {', '.join(missing)}")
    manifest = {
        "schema": "ntca.portable-python/1.0.0",
        "python_version": PYTHON_VERSION,
        "source": "python.org official Windows x64 component MSIs",
        "components": [
            {"file": name, "sha256": digest}
            for name, digest in COMPONENTS.items()
        ],
        "wheels": wheel_records,
    }
    (args.output_dir / "runtime-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Portable runtime: {args.output_dir}")
    print(f"Files: {sum(1 for path in args.output_dir.rglob('*') if path.is_file())}")
    return 0


def _obtain_component(cache_dir: Path, name: str, expected: str) -> Path:
    target = cache_dir / name
    if not target.exists() or _sha256(target) != expected:
        temporary = target.with_suffix(target.suffix + ".download")
        with urlopen(f"{BASE_URL}/{name}") as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        if _sha256(temporary) != expected:
            temporary.unlink(missing_ok=True)
            raise SystemExit(f"SHA-256 mismatch for {name}")
        temporary.replace(target)
    return target


def _merge_tree(source: Path, target: Path) -> None:
    for item in source.iterdir():
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
