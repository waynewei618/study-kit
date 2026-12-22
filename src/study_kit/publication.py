"""先暂存交付文件。PDF 等待目检，正式发布前复核输入和已有成品。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Collection
from pathlib import Path

from .build_print_material import publish


def digest(file: Path) -> str | None:
    if not file.exists():
        return None
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _normalize_allowed_root(entry: str) -> Path:
    path = Path(entry)
    if path.is_absolute() or not path.parts or ".." in path.parts or path == Path("."):
        raise ValueError(f"允许写入目录必须是安全的相对路径：{entry}")
    return path


class Publication:
    """两阶段暂存与目检发布器。"""

    def __init__(
        self,
        root: Path,
        temp: Path,
        *,
        allowed_roots: Collection[str],
        pending_dir: Path,
    ):
        normalized = tuple(_normalize_allowed_root(entry) for entry in allowed_roots)
        if not normalized:
            raise ValueError("allowed_roots 不能为空")
        self.root = root.resolve()
        self.temp = temp
        self.allowed_roots = normalized
        self.pending = pending_dir.resolve()
        self.inputs: dict[str, str | None] = {}
        self.numbered: dict[str, list[str]] = {}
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

    def handouts(self, folder: Path) -> list[str]:
        names = sorted(p.name for p in folder.glob("[0-9][0-9][0-9]_*.pdf"))
        self.numbered[str(folder)] = names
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
        outputs = {str(dst.relative_to(self.root)): digest(src) for dst, src in self.files.items()}
        if None in outputs.values():
            raise FileNotFoundError("构建未产生全部文件")
        result["files"] = list(outputs)
        if not self.pages:
            publish(self.files, self.temp)
            return dict(result, status="完成")
        data = dict(
            key=key,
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
        for folder, names in data["numbered"].items():
            if self.handouts(Path(folder)) != names:
                raise ValueError("讲义编号已有变化，请重新核对")
        for name, old in data["inputs"].items():
            if digest(Path(name)) != old:
                raise ValueError(f"输入或原件已变更，需重新核验 {name}")
        files = {}
        for rel, sha in data["outputs"].items():
            rel_path = Path(rel)
            staged = directory / rel_path
            dest = self.root / rel_path
            if (
                dest.resolve() != dest
                or staged.resolve() != staged
                or not self._is_allowed(rel_path)
                or str(dest) not in data["inputs"]
                or digest(staged) != sha
            ):
                raise ValueError(f"待发布文件与验收清单不一致 {rel}")
            # 保留已审稿，发布中断后可直接重试。
            copy = self.temp / str(len(files))
            shutil.copy2(staged, copy)
            files[dest] = copy
        publish(files, self.temp)
        shutil.rmtree(directory)
        return dict(data["result"], status="完成", pages=data["pages"])
