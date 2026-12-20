"""Build a local, allowlisted GitHub source tree and Python packages. No publishing."""

import base64
import csv
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from email.parser import BytesHeaderParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "release-files.txt"
EPOCH = 1704067200
SENSITIVE = re.compile(
    rb"(?i)(?:liepin_(?:user|mcp)_token_|github_pat_|gh[pousr]_)[\w.-]{10,}"
    rb"|-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"
    rb"|https?://(?:www\.)?liepin\.com/job/[0-9]{7,}\.shtml"
    rb"|/(?:home|Users)/[^/ \n]+/|[a-z]:\\Users\\[^\\\n]+\\"
    rb"|(?:x-user-token|liepin_mcp_token)[\"']?\s*[:=]\s*[\"'][^\"'\s]{10,}[\"']"
)


def scan(name: str, data: bytes) -> None:
    """A targeted tripwire, not a replacement for reviewing the files."""
    data.decode("utf-8")
    if SENSITIVE.search(data) or b"\0" in data:
        raise ValueError(f"Review private data in {name}")


def public_files(root: Path) -> dict[str, bytes]:
    manifest = root / MANIFEST
    if manifest.is_symlink():
        raise ValueError("Refuse a symlinked file list")
    names = manifest.read_text(encoding="utf-8").splitlines()
    if MANIFEST not in names or names != sorted(set(names)):
        raise ValueError("Expected one sorted, unique list including itself")
    public = {}
    for name in names:
        relative = PurePosixPath(name)
        if (
            not relative.parts
            or relative.is_absolute()
            or relative.as_posix() != name
            or any(
                part in {"..", "private", "dist", "build", "prototype", "__pycache__"}
                or (
                    part.startswith(".") and part not in {".gitattributes", ".github", ".gitignore"}
                )
                for part in relative.parts
            )
            or not re.fullmatch(r"[a-zA-Z0-9._/-]+", name)
        ):
            raise ValueError("Unsafe path in release list")
        path = root / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Missing file or symlink in release list: {name}")
        data = path.read_bytes()
        scan(name, data)
        public[name] = data
    for name, data in public.items():
        if name.endswith(".md"):
            for target in re.findall(r"\]\(([^)\s]+)\)", data.decode()):
                if target.startswith(("https://", "#")):
                    continue
                path = (root / name).parent / target.split("#", 1)[0]
                if path.resolve().relative_to(root).as_posix() not in public:
                    raise ValueError(f"Broken local link in {name}")
    return public


def check_license(metadata: bytes, public: dict[str, bytes]) -> None:
    headers = BytesHeaderParser().parsebytes(metadata)
    if headers.get_all("License-Expression") != ["MIT"] or headers.get_all("License-File") != [
        "LICENSE"
    ]:
        raise ValueError("Distribution must declare the MIT license and include LICENSE")
    if not public.get("LICENSE", b"").startswith(b"MIT License\n"):
        raise ValueError("Missing MIT license text")


def check_wheel(wheel: Path, public: dict[str, bytes]) -> None:
    expected = {k.removeprefix("src/"): v for k, v in public.items() if k.startswith("src/")}
    metadata = wheel.name.removesuffix("-py3-none-any.whl") + ".dist-info/"
    members = set(expected) | {
        metadata + name
        for name in ("METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "RECORD")
    }
    members.add(metadata + "licenses/LICENSE")
    with zipfile.ZipFile(wheel) as z:
        if sorted(z.namelist()) != sorted(members):
            raise ValueError("Wheel file inventory differs from the public source list")
        check_license(z.read(metadata + "METADATA"), public)
        if z.read(metadata + "licenses/LICENSE") != public["LICENSE"]:
            raise ValueError("Wheel license differs from the public source")
        record = metadata + "RECORD"
        rows = list(csv.reader(io.StringIO(z.read(record).decode())))
        if sorted(row[0] for row in rows) != sorted(members):
            raise ValueError("Wheel RECORD inventory mismatch")
        for name, digest, size in rows:
            data = z.read(name)
            scan(name, data)
            if name in expected and data != expected[name]:
                raise ValueError(f"Wheel content differs for {name}")
            if name == record:
                if digest or size:
                    raise ValueError("Unexpected RECORD self-hash")
                continue
            encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            if digest != "sha256=" + encoded or size != str(len(data)):
                raise ValueError(f"Invalid RECORD checksum for {name}")


def check_sdist(archive: Path, public: dict[str, bytes]) -> None:
    prefix = archive.name.removesuffix(".tar.gz") + "/"
    generated = {"PKG-INFO", "setup.cfg"}
    generated.update(
        "src/jobslug.egg-info/" + name
        for name in (
            "PKG-INFO",
            "SOURCES.txt",
            "dependency_links.txt",
            "entry_points.txt",
            "requires.txt",
            "top_level.txt",
        )
    )
    seen = set()
    with tarfile.open(archive) as tar:
        for entry in tar:
            if entry.isdir():
                continue
            name = entry.name.removeprefix(prefix)
            if (
                not entry.isfile()
                or name == entry.name
                or name in seen
                or (name not in public and name not in generated)
            ):
                raise ValueError("Unexpected sdist entry")
            source = tar.extractfile(entry)
            if source is None:
                raise ValueError("Unreadable sdist entry")
            data = source.read()
            scan(name, data)
            if name == "PKG-INFO":
                check_license(data, public)
            if name in public and data != public[name]:
                raise ValueError(f"Source distribution content differs for {name}")
            seen.add(name)
    missing = (public.keys() | {"PKG-INFO"}) - seen
    if missing:
        raise ValueError(f"Missing sdist files: {sorted(missing)}")


def normalize_sdist(archive: Path) -> None:
    """Remove local user/group names, host IDs and creation times from a validated sdist."""
    clean = archive.with_suffix(".tmp")
    with (
        tarfile.open(archive) as original,
        clean.open("wb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=EPOCH) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as target,
    ):
        for member in sorted(original, key=lambda entry: entry.name):
            if not (member.isfile() or member.isdir()):
                raise ValueError("Unexpected archive entry")
            entry = tarfile.TarInfo(member.name)
            entry.type = member.type
            entry.mode = 0o755 if member.isdir() else 0o644
            entry.mtime = EPOCH
            entry.size = member.size
            target.addfile(entry, original.extractfile(member) if member.isfile() else None)
    clean.replace(archive)


def main() -> None:
    public = public_files(ROOT)
    metadata = tomllib.loads(public["pyproject.toml"].decode())["project"]
    version = metadata["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[.a-z]+\d+)?", version):
        raise ValueError("Unexpected version")
    if f'__version__ = "{version}"'.encode() not in public["src/jobslug/__init__.py"]:
        raise ValueError("Package version differs from project metadata")
    if (
        metadata.get("license") != "MIT"
        or metadata.get("license-files") != ["LICENSE"]
        or "LICENSE" not in public
    ):
        raise ValueError("Resolve missing MIT license text or metadata")
    base = "jobslug-" + version
    dest = ROOT / "dist"
    if dest.is_symlink():
        raise ValueError("Refuse a symlinked output directory")
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jobslug-", dir=dest) as work:
        root = Path(work)
        staging = root / base
        archive = root / (base + "-github.zip")
        with zipfile.ZipFile(archive, "w") as z:
            for name, payload in public.items():
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
                info = zipfile.ZipInfo(f"{base}/{name}")
                info.external_attr = 0o100644 << 16
                info.create_system = 3
                z.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(archive) as z:
            if len(z.namelist()) != len(public) or any(
                z.read(f"{base}/{k}") != v for k, v in public.items()
            ):
                raise ValueError("GitHub archive content mismatch")
        env = {
            k: os.environ[k]
            for k in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR")
            if k in os.environ
        }
        env.update(PYTHONUTF8="1", SOURCE_DATE_EPOCH=str(EPOCH))
        subprocess.run(
            [sys.executable, "-I", "-m", "build", "--no-isolation", "--outdir", str(root)],
            cwd=staging,
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        wheel = root / (base + "-py3-none-any.whl")
        sdist = root / (base + ".tar.gz")
        check_wheel(wheel, public)
        check_sdist(sdist, public)
        normalize_sdist(sdist)
        check_sdist(sdist, public)
        outputs = [archive, wheel, sdist]
        checksums = root / (base + "-SHA256SUMS")
        checksums.write_text(
            "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in outputs),
            encoding="ascii",
            newline="\n",
        )
        for artifact in [*outputs, checksums]:
            artifact.replace(dest / artifact.name)
        print(
            json.dumps(
                {
                    "version": version,
                    "public_files": len(public),
                    "artifacts": [p.name for p in outputs],
                    "license": metadata.get("license"),
                    "published": False,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
