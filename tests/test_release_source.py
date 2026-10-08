"""Release identities must survive a Git-less Windows export without accepting dirty inputs."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

import build_exe
from tools import build_win7_local_output as local_builder
from tools import release_source


@pytest.fixture
def source_tree(tmp_path, monkeypatch):
    for name in ("PETROL_SOURCE_COMMIT", "PETROL_SOURCE_MANIFEST", "PETROL_BUILD_ID", "PETROL_DELIVERY_DIR"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "source"
    static = root / "src/petrol_station_app/static"
    static.mkdir(parents=True)
    (root / "build_exe.py").write_text("# committed build\n", encoding="utf-8")
    (static / "app.js").write_text("console.log('committed');\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Release Tests", "-c", "user.email=release@example.invalid", "commit", "-qm", "source"], check=True)
    manifest, archive = release_source.create_source_manifest(root)
    proof = root / release_source.MANIFEST_NAME
    proof.write_text(json.dumps(manifest), encoding="utf-8")
    return root, manifest["source_snapshot_commit"], proof


def without_git(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("Windows Git cannot resolve a Linux worktree .git")
    monkeypatch.setattr(release_source.subprocess, "check_output", unavailable)


def test_committed_git_snapshot_and_explicit_sha_must_agree(source_tree, monkeypatch):
    root, commit, proof = source_tree
    assert release_source.validated_source_commit(root) == commit
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", "a" * 40)
    with pytest.raises(RuntimeError, match="HEAD 不一致"):
        release_source.validated_source_commit(root)


@pytest.mark.parametrize("invalid", ["nogit", "abcdef0", "A" * 40, "a" * 41])
def test_short_or_noncanonical_source_identity_is_rejected(source_tree, monkeypatch, invalid):
    root, commit, proof = source_tree
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", invalid)
    with pytest.raises(RuntimeError, match="完整的40位"):
        release_source.validated_source_commit(root)


def test_windows_unc_source_requires_both_sha_and_content_proof(source_tree, monkeypatch):
    root, commit, proof = source_tree
    without_git(monkeypatch)
    with pytest.raises(RuntimeError, match="禁止 nogit"):
        release_source.validated_source_commit(root)
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", commit)
    assert release_source.validated_source_commit(root) == commit
    proof.unlink()
    with pytest.raises(RuntimeError, match="来源清单"):
        release_source.validated_source_commit(root)


@pytest.mark.parametrize("relative", ["build_exe.py", "src/petrol_station_app/static/app.js"])
def test_changed_build_or_static_content_is_rejected_without_git(source_tree, monkeypatch, relative):
    root, commit, proof = source_tree
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", commit)
    without_git(monkeypatch)
    (root / relative).write_text("changed after export\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="与来源清单不一致"):
        release_source.validated_source_commit(root)


def test_unregistered_static_file_cannot_be_bundled(source_tree):
    root, commit, proof = source_tree
    (root / "src/petrol_station_app/static/private.xlsx").write_bytes(b"customer source")
    with pytest.raises(RuntimeError, match="未登记文件"):
        release_source.verify_source_manifest(root, proof, commit)


@pytest.mark.parametrize("relative", ["../outside.py", "/outside.py", "C:/outside.py", "src\\outside.py"])
def test_source_manifest_never_reads_outside_export(source_tree, relative):
    root, commit, proof = source_tree
    manifest = json.loads(proof.read_text(encoding="utf-8"))
    manifest["files"][relative] = "a" * 64
    proof.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(RuntimeError, match="非法文件路径"):
        release_source.verify_source_manifest(root, proof, commit)


def test_manifest_identity_cannot_be_relabelled(source_tree):
    root, commit, proof = source_tree
    with pytest.raises(RuntimeError, match="完整源码 SHA"):
        release_source.verify_source_manifest(root, proof, "a" * 40)


def test_dirty_git_worktree_cannot_generate_commit_proof(source_tree):
    root, commit, proof = source_tree
    (root / "build_exe.py").write_text("# unsaved build change\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="未提交内容"):
        release_source.create_source_manifest(root)


def test_export_is_clean_snapshot_and_refuses_to_overwrite(source_tree, tmp_path, monkeypatch):
    root, commit, proof = source_tree
    export = tmp_path / "windows-source"
    monkeypatch.setattr(sys, "argv", ["release_source.py", "--root", str(root), "--export-dir", str(export)])
    release_source.main()
    assert not (export / ".git").exists()
    assert release_source.verify_source_manifest(export, export / release_source.MANIFEST_NAME, commit) == commit
    without_git(monkeypatch)
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", commit)
    assert release_source.validated_source_commit(export) == commit
    # Test overwrite prevention independently of Git availability.
    monkeypatch.undo()
    monkeypatch.setattr(sys, "argv", ["release_source.py", "--root", str(root), "--export-dir", str(export)])
    with pytest.raises(RuntimeError, match="目录必须为空"):
        release_source.main()


@pytest.mark.parametrize("requested", ["win7-x86-20261008-1234567", "win-x64-20261008-fffffff", "win-x64-20260230-{short}", "win-x64-nogit"])
def test_build_id_must_bind_architecture_calendar_and_source(source_tree, monkeypatch, requested):
    root, commit, proof = source_tree
    monkeypatch.setattr(build_exe, "ROOT", root)
    monkeypatch.setenv("PETROL_BUILD_ID", requested.format(short=commit[:7]))
    with pytest.raises((RuntimeError, ValueError)):
        build_exe.build_line_id("win-x64")


def test_windows_proof_allows_committed_frontend_skip_and_preserves_full_identity(source_tree, monkeypatch, tmp_path):
    root, commit, proof = source_tree
    without_git(monkeypatch)
    monkeypatch.setattr(build_exe, "ROOT", root)
    monkeypatch.setenv("PETROL_SOURCE_COMMIT", commit)
    monkeypatch.setenv("PETROL_BUILD_ID", "win-x64-20261008-" + commit[:7])
    monkeypatch.setattr(build_exe.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no Git")))
    build_exe.require_committed_frontend_assets()
    assert build_exe.require_committed_release_inputs() == commit
    assert build_exe.build_line_id("win-x64") == "win-x64-20261008-" + commit[:7]
    assert build_exe.write_source_commit_file(tmp_path / "work", commit).read_text().strip() == commit


def test_local_output_is_partitioned_by_version_architecture_and_full_commit(tmp_path):
    x64 = local_builder.local_build_paths("win-x64", "a" * 40, tmp_path)
    x86 = local_builder.local_build_paths("win7-x86", "a" * 40, tmp_path)
    next_commit = local_builder.local_build_paths("win-x64", "b" * 40, tmp_path)
    assert len({x64["root"], x86["root"], next_commit["root"]}) == 3
    assert x64["root"] == tmp_path / "PetrolStationBuild/3.0.0-test.5/win-x64" / ("a" * 40)
    assert len(set(x64.values())) == 4


@pytest.mark.parametrize("directory", ["relative-build", "\\\\wsl.localhost\\Ubuntu-24.04\\tmp"])
def test_local_output_cannot_use_relative_or_unc_directory(directory):
    with pytest.raises(RuntimeError, match="absolute local directory"):
        local_builder.local_build_paths("win-x64", "a" * 40, directory)


@pytest.mark.parametrize("line", ["win-x64", "win7-x86"])
def test_packaging_source_change_is_detected_before_delivery(monkeypatch, tmp_path, line):
    import build_win7_x86

    builder = build_exe if line == "win-x64" else build_win7_x86
    commits = iter(["a" * 40, "b" * 40])
    monkeypatch.setattr(builder, "require_committed_release_inputs", lambda: next(commits))
    monkeypatch.setattr(builder, "inject_build_id", lambda line: line + "-20261008-aaaaaaa")
    monkeypatch.setattr(builder, "build_frontend", lambda: None)
    monkeypatch.setattr(builder, "DIST_DIR", tmp_path / "dist")
    monkeypatch.setattr(builder, "BUILD_DIR" if line == "win-x64" else "WIN7_BUILD_DIR", tmp_path / "work")
    monkeypatch.setattr(builder, "pyinstaller_command", lambda **kwargs: ["pyinstaller"])
    monkeypatch.setattr(builder.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(builder, "package_zip", lambda path: pytest.fail("source changed; publishing must not continue"))
    if line == "win7-x86":
        monkeypatch.setattr(builder, "validate_build_environment", lambda: None)
        monkeypatch.setattr(builder, "app_local_runtime_binaries", lambda: [])
    with pytest.raises(RuntimeError, match="源码提交在打包期间变化"):
        builder.main()


@pytest.mark.parametrize("line,name", [("win-x64", "PetrolStationApp"), ("win7-x86", "PetrolStationApp-Win7-x86")])
def test_local_builder_uses_only_its_partition_and_preserves_old_delivery(tmp_path, monkeypatch, line, name):
    old = tmp_path / "PetrolStationBuild/dist/PetrolStationApp.zip"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous package")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("PETROL_DELIVERY_DIR", raising=False)
    monkeypatch.setattr(local_builder, "validated_source_commit", lambda root: "a" * 40)
    monkeypatch.setattr(sys, "argv", ["build_win7_local_output.py", "--arch", line])
    builder = local_builder.build_exe if line == "win-x64" else local_builder.build_win7_x86
    # Restore module globals modified by the wrapper after each test.
    monkeypatch.setattr(builder, "DIST_DIR", builder.DIST_DIR)
    work_attribute = "BUILD_DIR" if line == "win-x64" else "WIN7_BUILD_DIR"
    monkeypatch.setattr(builder, work_attribute, getattr(builder, work_attribute))
    locations = local_builder.local_build_paths(line, "a" * 40, tmp_path)

    def fake_pack():
        assert builder.DIST_DIR == locations["dist"]
        assert getattr(builder, work_attribute) == locations["work"]
        builder.DIST_DIR.mkdir(parents=True)
        (builder.DIST_DIR / (name + ".zip")).write_bytes(b"new package")

    monkeypatch.setattr(builder, "main", fake_pack)
    local_builder.main()
    assert (locations["delivery"] / (name + ".zip")).read_bytes() == b"new package"
    assert old.read_bytes() == b"previous package"
