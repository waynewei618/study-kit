"""先暂存交付文件。PDF 等待目检，正式发布前复核输入和已有成品。"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
from collections.abc import Collection, Mapping, Sequence
from contextlib import ExitStack, suppress
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Protocol
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from .build_print_material import publish

DEFAULT_HANDOUT_PATTERN = "[0-9][0-9][0-9]_*.pdf"


@dataclass(frozen=True)
class ArtifactRecord:
    rel_path: str
    sha256: str
    size: int
    mime_type: str
    pages: int | None = None


@dataclass(frozen=True)
class PublishManifest:
    workspace: str
    flow: str
    key: str
    approval: str | None
    published_at: str
    artifacts: tuple[ArtifactRecord, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"

    @classmethod
    def read(cls, path: Path) -> PublishManifest:
        data = json.loads(path.read_text(encoding="utf-8"))
        artifacts = tuple(ArtifactRecord(**record) for record in data.pop("artifacts"))
        return cls(**data, artifacts=artifacts)


class ArtifactSink(Protocol):
    def publish(self, manifest: PublishManifest, root: Path) -> dict:
        """Deliver the files listed in the manifest relative to the final root."""
        ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class HttpArtifactSink:
    """POST a multipart delivery to a caller-provided HTTP endpoint."""

    endpoint: str
    headers: Mapping[str, str] | None = None
    target_root: str = ""
    timeout: float = 60.0

    def publish(self, manifest: PublishManifest, root: Path) -> dict:
        if urlsplit(self.endpoint).scheme not in {"http", "https"}:
            raise ValueError("artifact endpoint must use HTTP or HTTPS")
        root = root.resolve()
        boundary = uuid4().hex
        start = f"--{boundary}\r\n"
        end = f"--{boundary}--\r\n".encode()
        target = self.target_root.encode()
        manifest_json = manifest.to_json().encode()
        with ExitStack() as stack:
            parts: list[tuple[bytes, BinaryIO, int]] = [
                (
                    (start + 'Content-Disposition: form-data; name="target_root"\r\n\r\n').encode(),
                    BytesIO(target),
                    len(target),
                ),
                (
                    (start + 'Content-Disposition: form-data; name="manifest"; filename="manifest.json"\r\n'
                     'Content-Type: application/json\r\n\r\n').encode(),
                    BytesIO(manifest_json),
                    len(manifest_json),
                ),
            ]
            for artifact in manifest.artifacts:
                rel = _normalize_relative_path(artifact.rel_path)
                path = root / rel
                if path.resolve() != path or not path.is_file():
                    raise ValueError(f"invalid artifact path: {artifact.rel_path}")
                if any(ch in artifact.rel_path or ch in artifact.mime_type for ch in "\r\n"):
                    raise ValueError("invalid multipart artifact metadata")
                stream = stack.enter_context(path.open("rb"))
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
                if stream.tell() != artifact.size or sha != artifact.sha256:
                    raise ValueError(f"artifact changed since publication: {artifact.rel_path}")
                stream.seek(0)
                name = artifact.rel_path.replace("\\", "\\\\").replace('"', '\\"')
                prefix = (
                    start + f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'
                    f"Content-Type: {artifact.mime_type}\r\n\r\n"
                ).encode()
                parts.append((prefix, stream, artifact.size))

            def body():
                for prefix, stream, _ in parts:
                    yield prefix
                    yield from iter(lambda: stream.read(64 * 1024), b"")
                    yield b"\r\n"
                yield end

            request = Request(self.endpoint, data=body(), headers=dict(self.headers or {}), method="POST")
            request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
            content_length = sum(len(prefix) + size + 2 for prefix, _, size in parts) + len(end)
            request.add_header("Content-Length", str(content_length))
            with build_opener(_NoRedirect()).open(request, timeout=self.timeout) as response:
                payload = response.read()

        receipt = json.loads(payload) if payload else {}
        if not isinstance(receipt, dict):
            raise ValueError("artifact endpoint response must be a JSON object")
        return receipt


def digest(file: Path) -> str | None:
    if not file.exists():
        return None
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _normalize_relative_path(entry: str) -> Path:
    path = Path(entry)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError(f"必须使用安全的相对路径：{entry}")
    return path


def _artifact_record(rel: str, file: Path, sha: str, pages: int | None = None) -> ArtifactRecord:
    return ArtifactRecord(rel, sha, file.stat().st_size, mimetypes.guess_type(rel)[0] or "application/octet-stream", pages)


class Publication:
    """两阶段暂存与目检发布器。"""

    def __init__(
        self,
        root: Path,
        temp: Path,
        *,
        allowed_roots: Collection[str],
        pending_dir: Path,
        sinks: Sequence[ArtifactSink] = (),
        workspace: str = "",
        flow: str = "",
    ):
        normalized = tuple(_normalize_relative_path(entry) for entry in allowed_roots)
        if not normalized:
            raise ValueError("allowed_roots 不能为空")
        self.root = root.resolve()
        self.temp = temp
        self.allowed_roots = normalized
        self.pending = pending_dir.resolve()
        self.sinks = tuple(sinks)
        self.workspace = workspace
        self.flow = flow
        self.inputs: dict[str, str | None] = {}
        self.numbered: dict[str, dict[str, list[str]]] = {}
        self.files: dict[Path, Path] = {}
        self.pages: dict[str, int] = {}

    def _is_allowed(self, rel: Path) -> bool:
        if rel.is_absolute() or ".." in rel.parts or not rel.parts:
            return False
        return any(rel == allowed or rel.is_relative_to(allowed) for allowed in self.allowed_roots)

    def observe(self, file: Path) -> Path:
        if str(file) not in self.inputs:
            self.inputs[str(file)] = digest(file)
        return file

    def source(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"缺少材料 {path}")
        return self.observe(path)

    def handouts(self, folder: Path, pattern: str = DEFAULT_HANDOUT_PATTERN) -> list[str]:
        names = sorted(p.relative_to(folder).as_posix() for p in folder.glob(pattern) if p.is_file())
        self.numbered.setdefault(str(folder.resolve()), {})[pattern] = names
        return names

    def stage(self, file: Path) -> Path:
        target = file.resolve()
        rel = target.relative_to(self.root)
        if not self._is_allowed(rel):
            raise ValueError(f"禁止写入 {target}")
        self.observe(target)
        staged = self.temp / "output" / rel
        staged.parent.mkdir(parents=True, exist_ok=True)
        self.files[target] = staged
        return staged

    def copy(self, source: Path, dest: Path) -> None:
        if source.resolve() != dest.resolve():
            shutil.copy2(source, self.stage(dest))

    def finish(self, key: str, result: dict) -> dict:
        outputs = {}
        artifacts = []
        for dst, src in self.files.items():
            sha = digest(src)
            if sha is None:
                raise FileNotFoundError("构建未产生全部文件")
            rel = dst.relative_to(self.root).as_posix()
            outputs[rel] = sha
            if not self.pages:
                artifacts.append(_artifact_record(rel, src, sha))
        result["files"] = list(outputs)
        if not self.pages:
            return self._commit_delivery(
                self.files, result, key, tuple(artifacts), workspace=self.workspace, flow=self.flow
            )
        data = dict(
            key=key,
            workspace=self.workspace,
            flow=self.flow,
            inputs=self.inputs,
            numbered=self.numbered,
            outputs=outputs,
            result=result,
            pages=self.pages,
        )
        token = fingerprint(data)
        directory = self.pending / token
        self.pending.mkdir(exist_ok=True, parents=True)
        (self.temp / "output/manifest.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        if not directory.exists():
            shutil.move(str(self.temp / "output"), str(directory))
        return dict(
            result,
            status="待目检",
            approval=token,
            directory=str(directory),
            pages=self.pages,
        )

    def approve(self, key: str, token: str) -> dict:
        if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{64}", token):
            raise ValueError("目检码无效")
        directory = self.pending / token
        data = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if fingerprint(data) != token or data["key"] != key:
            raise ValueError("任务或验收清单已变化，请重新构建")
        for folder, patterns in data["numbered"].items():
            if isinstance(patterns, list):
                patterns = {DEFAULT_HANDOUT_PATTERN: patterns}
            for pattern, names in patterns.items():
                if self.handouts(Path(folder), pattern) != names:
                    raise ValueError("讲义编号已有变化，请重新核对")
        for name, old in data["inputs"].items():
            if digest(Path(name)) != old:
                raise ValueError(f"输入或原件已变更，需重新核验 {name}")
        files = {}
        artifacts = []
        for rel, sha in data["outputs"].items():
            rel_path = Path(rel)
            staged = directory / rel_path
            dest = self.root / rel_path
            if (
                dest.resolve() != dest
                or staged.resolve() != staged
                or not self._is_allowed(rel_path)
                or str(dest) not in data["inputs"]
                or not staged.is_file()
            ):
                raise ValueError(f"待发布文件与验收清单不一致 {rel}")
            # 保留已审稿，发布中断后可直接重试。
            copy = self.temp / str(len(files))
            shutil.copy2(staged, copy)
            if digest(copy) != sha:
                raise ValueError(f"待发布文件与验收清单不一致 {rel}")
            files[dest] = copy
            artifacts.append(_artifact_record(rel_path.as_posix(), copy, sha, data["pages"].get(rel)))
        return self._commit_delivery(
            files,
            dict(data["result"], pages=data["pages"]),
            key,
            tuple(artifacts),
            workspace=data.get("workspace", self.workspace),
            flow=data.get("flow", self.flow),
            approval=token,
        )

    def _commit_delivery(
        self,
        files: dict[Path, Path],
        result: dict,
        key: str,
        artifacts: tuple[ArtifactRecord, ...],
        *,
        workspace: str,
        flow: str,
        approval: str | None = None,
    ) -> dict:
        manifest = PublishManifest(
            workspace=workspace,
            flow=flow,
            key=key,
            approval=approval,
            published_at=datetime.now(timezone.utc).isoformat(),
            artifacts=artifacts,
        )
        published = self.pending / "published"
        published.mkdir(parents=True, exist_ok=True)
        manifest_path = published / f"{uuid4().hex}.json"
        prepared = manifest_path.with_suffix(".json.pending")
        try:
            with prepared.open("x", encoding="utf-8") as stream:
                stream.write(manifest.to_json())
                stream.flush()
                os.fsync(stream.fileno())
            publish(files, self.temp)
        except BaseException:
            with suppress(OSError):
                prepared.unlink(missing_ok=True)
            raise

        result = dict(result, status="完成")
        try:
            prepared.replace(manifest_path)
        except OSError as exc:
            return dict(result, manifest_path=str(prepared), manifest_error=str(exc), sink_status="失败", sink_receipts=[])

        if approval is not None:
            try:
                shutil.rmtree(self.pending / approval)
            except OSError as exc:
                result["cleanup_error"] = str(exc)
        receipts = []
        for sink in self.sinks:
            try:
                receipt = sink.publish(manifest, self.root)
            except Exception as exc:
                receipts.append(dict(status="失败", error=str(exc)))
            else:
                receipts.append(dict(status="完成", receipt=receipt))
        return dict(
            result,
            manifest_path=str(manifest_path),
            sink_status="失败" if any(entry["status"] == "失败" for entry in receipts) else "完成",
            sink_receipts=receipts,
        )
