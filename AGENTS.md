# study-kit 仓库约定

- 本仓库为**公开仓**（public），只存放通用打印、校验、两阶段发布、教材归档引擎代码、字体资源、离线测试和纯技术文档。
- 严禁提交学生画像、教学提示词、具体学校信息、个人本机路径、密钥、Token、`.env`、教材 PDF、浏览器会话或跟踪清单。
- 所有业务差异（学生名、目录白名单、待验收目录、排版配置、自定义 TeX 构建器、领域讲义校验钩子、教材输出与工作目录）必须由调用方通过参数或配置对象传入，不在库内硬编码。
- 字体资源统一放在 `src/study_kit/fonts/` 并通过 `importlib.resources` 读取，不依赖仓库外部路径。
- 测试必须仅使用 `tmp_path` 离线运行；依赖 `libreoffice` 或 `poppler` 的测试保留 `skipUnless` 保护。
- 提交前运行 `pytest -q` 并执行敏感词排查；GitHub Actions `cpu-ci` 在 `pull_request` 上使用 `ubuntu-latest` 必跑，不加 `paths` 过滤。
