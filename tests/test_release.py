import io
import tarfile
import tomllib
from pathlib import Path

import pytest

from jobslug import __version__
from scripts.prepare_release import (
    EPOCH,
    MANIFEST,
    check_license,
    normalize_sdist,
    public_files,
    scan,
)


def test_public_tree_contains_offline_examples_and_no_private_research():
    root = Path(__file__).resolve().parents[1]
    public = public_files(root)
    assert {
        "README.md",
        "README.zh-CN.md",
        "src/jobslug/data/demo.json",
        "src/jobslug/skills/jobslug/SKILL.md",
        "benchmarks/detail_demo.py",
        "docs/architecture/cv-ranking-example.json",
        "scripts/check_stdio.py",
    } <= public.keys()
    assert not any(
        name.startswith(("prototype/", "dist/", ".venv/", "private/")) for name in public
    )
    assert not any(name.endswith((".png", ".tldr", ".whl")) for name in public)
    assert {
        path.relative_to(root).as_posix() for path in (root / "src/jobslug").rglob("*.py")
    } <= public.keys()
    metadata = tomllib.loads(public["pyproject.toml"].decode())["project"]
    lock = tomllib.loads(public["uv.lock"].decode())
    versions = [pkg["version"] for pkg in lock["package"] if pkg["name"] == "jobslug"]
    assert metadata["version"] == __version__ and versions == [__version__]
    assert metadata["license"] == "MIT"
    assert metadata["license-files"] == ["LICENSE"]
    assert public["LICENSE"].startswith(b"MIT License\n")
    assert b"Jobslug contributors" in public["LICENSE"]
    assert b"Permission is hereby granted, free of charge" in public["LICENSE"]


def test_license_check_rejects_missing_or_mismatched_distribution_license():
    files = {"LICENSE": b"MIT License\n"}
    headers = b"License-Expression: MIT\nLicense-File: LICENSE\n\n"
    check_license(headers, files)
    for wrong in (
        b"License-Expression: MIT\n",
        headers.replace(b"MIT", b"Apache-2.0"),
        headers.replace(b"LICENSE", b"LICENSE.other"),
        b"License-Expression: MIT\n" + headers,
    ):
        with pytest.raises(ValueError, match="MIT"):
            check_license(wrong, files)
    with pytest.raises(ValueError, match="MIT"):
        check_license(headers, {})


@pytest.mark.parametrize(
    "name",
    [
        "../outside",
        "/absolute",
        ".env",
        "prototype/sample.py",
        "private/item",
        "a/../../x",
        "bad\\path",
    ],
)
def test_release_disallows_private_paths(tmp_path, name):
    names = sorted([MANIFEST, name])
    (tmp_path / MANIFEST).write_text("\n".join(names), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe path"):
        public_files(tmp_path.resolve())


def test_release_rejects_broken_relative_link_and_ignores_unlisted_files(tmp_path):
    (tmp_path / MANIFEST).write_text("README.md\n" + MANIFEST, encoding="utf-8")
    (tmp_path / "private.md").write_text("fictional", encoding="utf-8")
    doc = tmp_path / "README.md"
    doc.write_text("[link](private.md)", encoding="utf-8")
    with pytest.raises(ValueError, match="Broken local link"):
        public_files(tmp_path.resolve())
    doc.write_text("example", encoding="utf-8")
    assert set(public_files(tmp_path.resolve())) == {MANIFEST, "README.md"}


@pytest.mark.parametrize(
    "data",
    [
        b"liepin_user_token_" + b"x" * 20,
        b"github_pat_" + b"y" * 60,
        b"-----BEGIN " + b"PRIVATE KEY-----",
        b"/home" + b"/example/projects",
        b"https://www.liepin.com/job/" + b"123456789.shtml",
    ],
)
def test_scan_does_not_echo_private_values(data):
    with pytest.raises(ValueError) as error:
        scan("fixture", data)
    assert data.decode() not in str(error.value)


def test_sdist_does_not_include_builder_identity_or_timestamps(tmp_path):
    archive = tmp_path / "fictional.tar.gz"
    with tarfile.open(archive, mode="w:gz") as tar:
        member = tarfile.TarInfo("fictional/data.txt")
        member.uid = member.gid = 3456
        member.gname = member.uname = "fictional-user"
        member.mtime = 12345
        member.size = 4
        tar.addfile(member, io.BytesIO(b"test"))
    normalize_sdist(archive)
    before = archive.read_bytes()
    normalize_sdist(archive)
    assert before == archive.read_bytes()
    with tarfile.open(archive) as tar:
        [entry] = tar.getmembers()
        assert entry.uid == entry.gid == 0 and not entry.uname and not entry.gname
        assert entry.mtime == EPOCH
        assert tar.extractfile(entry).read() == b"test"
