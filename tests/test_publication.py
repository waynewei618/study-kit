"""Offline delivery manifest and sink tests."""

import json
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from study_kit import ArtifactRecord, ArtifactSink, HttpArtifactSink, Publication, PublishManifest, digest, fingerprint


def test_finish_publishes_manifest_and_sends_final_files(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    target = root / "outputs" / "summary.txt"
    sink = Mock(spec=ArtifactSink)

    def deliver(manifest, final_root):
        assert final_root == root
        assert target.read_text(encoding="utf-8") == "final"
        assert [record.rel_path for record in manifest.artifacts] == ["outputs/summary.txt"]
        return {"received": 1}

    sink.publish.side_effect = deliver
    pub = Publication(
        root,
        tmp_path / "stage",
        allowed_roots=("outputs",),
        pending_dir=tmp_path / "pending",
        sinks=(sink,),
        workspace="workspace",
        flow="summary",
    )
    staged = pub.stage(target)
    staged.write_text("final", encoding="utf-8")
    (staged.parent / "intermediate.txt").write_text("draft", encoding="utf-8")

    result = pub.finish("sample", {"note": "done"})
    manifest = PublishManifest.read(Path(result["manifest_path"]))
    assert result["status"] == "完成"
    assert result["note"] == "done"
    assert result["sink_status"] == "完成"
    assert result["sink_receipts"] == [{"status": "完成", "receipt": {"received": 1}}]
    assert (manifest.workspace, manifest.flow, manifest.key, manifest.approval) == ("workspace", "summary", "sample", None)
    assert datetime.fromisoformat(manifest.published_at).utcoffset() == timedelta(0)
    assert manifest.artifacts == (ArtifactRecord("outputs/summary.txt", digest(target), 5, "text/plain"),)
    sink.publish.assert_called_once_with(manifest, root)


def test_approve_rechecks_custom_glob_and_keeps_local_files_on_sink_failure(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    pending = tmp_path / "pending"
    target = root / "outputs" / "sheet-1.pdf"
    target.parent.mkdir(parents=True)
    failure, success = Mock(spec=ArtifactSink), Mock(spec=ArtifactSink)
    failure.publish.side_effect = RuntimeError("delivery unavailable")

    def deliver(manifest, final_root):
        assert failure.publish.call_count == 1
        assert (final_root / manifest.artifacts[0].rel_path).read_bytes() == b"approved content"
        return {"received": 1}

    success.publish.side_effect = deliver
    pub = Publication(
        root, tmp_path / "stage", allowed_roots=("outputs",), pending_dir=pending,
        sinks=(failure, success), workspace="workspace", flow="handout",
    )
    assert pub.handouts(target.parent, pattern="sheet-*.pdf") == []
    pub.stage(target).write_bytes(b"approved content")
    pub.pages["outputs/sheet-1.pdf"] = 3
    preview = pub.finish("sample", {})
    failure.publish.assert_not_called()
    success.publish.assert_not_called()
    assert not target.exists()

    approver = Publication(
        root, tmp_path / "review", allowed_roots=("outputs",), pending_dir=pending, sinks=(failure, success)
    )
    approver.temp.mkdir()
    addition = target.parent / "sheet-2.pdf"
    addition.touch()
    with pytest.raises(ValueError, match="讲义编号已有变化"):
        approver.approve("sample", preview["approval"])
    addition.unlink()
    (target.parent / "001_other.pdf").touch()

    result = approver.approve("sample", preview["approval"])
    manifest = PublishManifest.read(Path(result["manifest_path"]))
    assert result["status"] == "完成"
    assert result["sink_status"] == "失败"
    assert result["sink_receipts"] == [
        {"status": "失败", "error": "delivery unavailable"},
        {"status": "完成", "receipt": {"received": 1}},
    ]
    assert target.read_bytes() == b"approved content"
    assert not Path(preview["directory"]).exists()
    assert (manifest.workspace, manifest.flow, manifest.approval) == ("workspace", "handout", preview["approval"])
    assert manifest.artifacts == (ArtifactRecord("outputs/sheet-1.pdf", digest(target), 16, "application/pdf", 3),)
    failure.publish.assert_called_once_with(manifest, root)
    success.publish.assert_called_once_with(manifest, root)


def test_approve_accepts_pending_manifest_from_previous_version(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    folder = root / "outputs"
    target = folder / "001_sample.pdf"
    pub = Publication(root, tmp_path / "stage", allowed_roots=("outputs",), pending_dir=tmp_path / "pending")
    pub.handouts(folder)
    pub.stage(target).write_bytes(b"approved")
    pub.pages["outputs/001_sample.pdf"] = 1
    preview = pub.finish("sample", {})

    directory = Path(preview["directory"])
    path = directory / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["workspace"], data["flow"]
    data["numbered"] = {str(folder): []}
    path.write_text(json.dumps(data), encoding="utf-8")
    approval = fingerprint(data)
    directory.rename(directory.with_name(approval))

    result = pub.approve("sample", approval)
    assert target.read_bytes() == b"approved"
    assert PublishManifest.read(Path(result["manifest_path"])).artifacts[0].pages == 1


@pytest.mark.parametrize("needs_approval", [False, True], ids=["direct", "approval"])
def test_manifest_write_failure_leaves_the_publication_retryable(tmp_path: Path, needs_approval: bool) -> None:
    root = tmp_path / "workspace"
    pending = tmp_path / "pending"
    target = root / "outputs" / ("sample.pdf" if needs_approval else "sample.txt")
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous")
    sink = Mock(spec=ArtifactSink)
    sink.publish.return_value = {"received": 1}
    pub = Publication(root, tmp_path / "stage", allowed_roots=("outputs",), pending_dir=pending, sinks=(sink,))
    staged = pub.stage(target)
    staged.write_bytes(b"final")
    approval = None
    if needs_approval:
        pub.pages["outputs/sample.pdf"] = 1
        preview = pub.finish("sample", {})
        approval = preview["approval"]
        staged = Path(preview["directory"]) / "outputs/sample.pdf"

    def commit():
        if approval is not None:
            return pub.approve("sample", approval)
        return pub.finish("sample", {})

    with patch("study_kit.publication.os.fsync", side_effect=OSError("cannot persist manifest")):
        with pytest.raises(OSError, match="cannot persist manifest"):
            commit()

    sink.publish.assert_not_called()
    assert target.read_bytes() == b"previous"
    assert staged.read_bytes() == b"final"
    assert list((pending / "published").iterdir()) == []

    result = commit()
    manifest_path = Path(result["manifest_path"])
    manifest = PublishManifest.read(manifest_path)
    assert manifest_path.suffix == ".json"
    assert target.read_bytes() == b"final"
    assert not staged.exists()
    assert manifest.approval == approval
    sink.publish.assert_called_once_with(manifest, root)


def test_manifest_rename_failure_preserves_replay_data_and_pending_review(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "workspace"
    pending = tmp_path / "pending"
    target = root / "outputs" / "sample.pdf"
    sink = Mock(spec=ArtifactSink)
    pub = Publication(root, tmp_path / "stage", allowed_roots=("outputs",), pending_dir=pending, sinks=(sink,))
    pub.stage(target).write_bytes(b"final")
    pub.pages["outputs/sample.pdf"] = 1
    preview = pub.finish("sample", {})

    original_replace = Path.replace

    def replace(path, destination):
        if path.suffix == ".pending":
            assert target.read_bytes() == b"final"
            raise OSError("cannot rename manifest")
        return original_replace(path, destination)

    with monkeypatch.context() as fault:
        fault.setattr(Path, "replace", replace)
        result = pub.approve("sample", preview["approval"])

    assert result["status"] == "完成"
    assert result["sink_status"] == "失败"
    assert result["manifest_error"] == "cannot rename manifest"
    sink.publish.assert_not_called()
    assert Path(preview["directory"]).is_dir()
    manifest_path = Path(result["manifest_path"])
    assert list((pending / "published").iterdir()) == [manifest_path]
    manifest = PublishManifest.read(manifest_path)
    assert manifest.approval == preview["approval"]
    assert manifest.artifacts[0].sha256 == digest(target)


def test_http_sink_posts_only_listed_artifacts_and_rejects_changed_files(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "outputs"
    output.mkdir()
    final = output / "sample.txt"
    final.write_bytes(b"final")
    (output / "draft.txt").write_bytes(b"draft")
    artifact = ArtifactRecord("outputs/sample.txt", digest(final), 5, "text/plain")
    manifest = PublishManifest("example", "print", "job", None, "2000-01-01T00:00:00+00:00", (artifact,))
    opener = Mock()
    monkeypatch.setattr("study_kit.publication.build_opener", lambda handler: opener)

    def send(request, *, timeout):
        assert timeout == 1.0
        assert request.get_method() == "POST"
        assert request.full_url == "https://example.invalid/deliver"
        assert request.get_header("X-example") == "test"
        body = b"".join(request.data)
        assert len(body) == int(request.get_header("Content-length"))
        content_type = request.get_header("Content-type")
        message = BytesParser(policy=policy.default).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + body)
        fields = {part.get_param("name", header="content-disposition"): part for part in message.iter_parts()}
        assert len(list(message.iter_parts())) == len(fields) == 3
        assert fields["target_root"].get_payload(decode=True) == b"delivery"
        assert fields["manifest"].get_filename() == "manifest.json"
        assert json.loads(fields["manifest"].get_payload(decode=True)) == json.loads(manifest.to_json())
        assert fields["files"].get_filename() == "outputs/sample.txt"
        assert fields["files"].get_payload(decode=True) == b"final"
        return BytesIO(b'{"received":1}')

    opener.open.side_effect = send
    sink = HttpArtifactSink("https://example.invalid/deliver", {"X-Example": "test"}, "delivery", timeout=1.0)
    assert sink.publish(manifest, tmp_path) == {"received": 1}
    final.write_bytes(b"other")
    with pytest.raises(ValueError, match="artifact changed since publication"):
        sink.publish(manifest, tmp_path)
    assert opener.open.call_count == 1
