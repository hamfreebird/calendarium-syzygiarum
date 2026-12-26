# 发布流程

本文是 `calendarium-syzygiarum` 的发布操作手册。正式上传只由 GitHub Release 触发的 [.github/workflows/publish.yml](.github/workflows/publish.yml) 完成；本地手工上传只作为该工作流不可用时的应急路径。

## 1. 已确认的发布政策

| 项目 | 政策 |
|---|---|
| 发布目标 | 直接发布正式 PyPI；上传前必须在本机完成全套预检；本流程不依赖 TestPyPI |
| 版本 | 语义化版本；首个公开版本为 `0.1.0`；标签为 `v0.1.0` |
| 版本号来源 | `src/syzygiarum/_version.py` 的 `__version__`；`pyproject.toml` 动态读取；`CITATION.cff` 与 `CHANGELOG.md` 同步更新并由检查脚本核对 |
| 星历 | 不内嵌到 wheel/sdist；首次使用自动下载。依次尝试 JPL SSD、JPL NAIF、已校验公共镜像，统一做大小和 SHA-256 校验 |
| 自动发布 | GitHub Release 的 `published` 事件触发 `publish.yml`；使用 PyPI **Trusted Publishing（GitHub OIDC）**，不保存长期 PyPI token |
| GitHub 配套 | 发布成功后工作流为同一个 Release 附加 wheel 与 sdist |
| 本地 token | 现有项目级 `.pypi_token` 仍保留在仓库目录并始终被 `.gitignore` 忽略；自动发布不使用它，可在项目建立后用于应急手动上传或撤销 |

**不变量**

- 同一个版本号和同一个文件名**绝不能上传两次**。PyPI 不允许覆盖已上传文件。
- 只有 `vX.Y.Z == "v" + __version__` 才允许创建 Release；`release_check.py` 在构建前后和上传前再次验证。
- 打包、发布、GitHub Release 资产附加都必须使用**同一个提交和标签**。不要从已带未提交改动的工作区构建发布包。

## 2. 一次性初始化

以下操作只需要做一次（或在前任维护者交接后做一次）。

### 2.1 确认本地工具

需要 Git、GitHub CLI（已登录且有该仓库管理权限）、Python 3.11+、构建工具：

```powershell
gh auth status
python -m pip install --upgrade build twine
```

### 2.2 保护本地 token 文件

仓库根目录的 `.pypi_token` 已在 `.gitignore` 中。不要执行 `git add -f .pypi_token`，不要把内容贴进 issue、PR、Release notes、聊天或日志。`scripts/release_check.py` 会：

- 检查被 Git 跟踪的路径中没有 token/secret 文件名；
- 扫描所有跟踪文本是否含形如 PyPI API token 的内容；
- 扫描 wheel/sdist 的每个成员；
- 如果本地存在 `.pypi_token`，验证它确实被 `.gitignore` 忽略。

### 2.3 配置 PyPI Trusted Publishing（pending publisher）

项目所有者登录 PyPI，打开 <https://pypi.org/manage/account/publishing/>，选择 **Add a new pending publisher**，填写与仓库工作流**逐字一致**的字段：

| PyPI 字段 | 值 |
|---|---|
| PyPI Project Name | `calendarium-syzygiarum` |
| Owner | `hamfreebird` |
| Repository name | `calendarium-syzygiarum` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

保存后，这个 pending publisher 将首次发布的 `publish.yml` 工作流绑定到项目名。发布成功后它会自动转为该项目的普通 Trusted Publisher，后续版本继续复用，不需要再次配置。

这是首个版本在项目尚不存在时获得发布权限的途径。**项目级 API token 不能用于创建新项目**；本项目已选择不再使用 GitHub Actions secret `PYPI_API_TOKEN`。PyPI 上项目的 Publishing 页面若显示待配置，字段必须与上表完全一致，尤其 `pypi` environment 和 `publish.yml` 文件名不能省略。

### 2.4 检查 GitHub 权限与环境

- 工作流声明了 `contents: write`（用于上传 Release 资产）与 `id-token: write`。PyPI 上传使用 GitHub OIDC 短期身份和 Trusted Publishing；`pypa/gh-action-pypi-publish` 以 `attestations: true` 生成 PEP 740 证明。工作流中**不应出现 PyPI password 或 API token**。
- 工作流使用名为 `pypi` 的 GitHub environment；名称必须与 PyPI pending publisher 的 Environment name 完全一致。建议在 GitHub 仓库 Settings → Environments → `pypi` 中配置 Required reviewers，至少 1 人人工批准后再上传。它是额外闸门；不配置也能运行。
- 如果 GitHub 组织策略把 `GITHUB_TOKEN` 默认权限限制为只读，需允许该仓库工作流申请写入，或把 `contents` 写权限改由 GitHub App/管理员处理；不要为了绕过限制把 token 存到普通文件里。

### 2.5 删除不再使用的 GitHub secret

切换 Trusted Publishing 后，GitHub 仓库里的 `PYPI_API_TOKEN` 不再被任何工作流使用，应立即删除（只删除名称，不读取值）：

```powershell
gh secret delete PYPI_API_TOKEN --repo hamfreebird/calendarium-syzygiarum
gh secret list --repo hamfreebird/calendarium-syzygiarum
```

本地 `.pypi_token` 按用户决定保留，仍被 `.gitignore` 忽略；自动流程不需要它。它是最初生成的项目级 token，在项目由 Trusted Publishing 创建后可用于应急手动上传，若不再需要可在 PyPI 撤销。

## 3. 常规发布步骤

以下示例以发布 `X.Y.Z` 为例。`0.1.0` 的实际命令可在计划文件中替换版本号得到。

### 3.1 同步并确认起点

```powershell
git switch main
git pull --ff-only
git status --short --branch
```

要求工作区无未提交修改，且从绿色 CI 的 `main` 开始。

### 3.2 修改版本与发布说明（一个提交）

1. 将 `src/syzygiarum/_version.py` 的 `__version__` 改为 `X.Y.Z`。
2. 更新 `CITATION.cff` 的 `version` 与 `date-released`。
3. 在 `CHANGELOG.md` 中把 `[Unreleased]` 的内容移到新标题 `## [X.Y.Z] - YYYY-MM-DD`，添加比较链接。
4. 新增 `docs/release-notes/X.Y.Z.md`（说明新增、变更、修复、升级注意事项、验证方式），作为 GitHub Release 正文。
5. 若安装方式、依赖、支持范围或精度政策有变化，同时更新 `README.md`、`docs/accuracy.md`、`RELEASING.md`。
6. 版本号不在 `pyproject.toml` 里重复写；它通过 `[tool.setuptools.dynamic]` 读取 `_version.py`。

### 3.3 本地预检（提交前可以做）

```powershell
python -m pip install -e ".[test]" build twine

# 若本机默认缓存没有 DE440，可执行；已有缓存会自动复用并校验
syzygiarum download

ruff check src tests scripts
pytest -q
python -m build
python -m twine check dist/*
python scripts/release_check.py --tag vX.Y.Z --dist-dir dist --check-pypi --allow-dirty
```

额外做一次干净环境安装验证：在本例中创建临时虚拟环境，安装刚构建的 wheel（不联网取旧版本），运行 CLI 冒烟测试，再删除该临时环境。

```powershell
$releaseVenv = Join-Path $env:TEMP "syzygiarum-release-smoke"
if (Test-Path $releaseVenv) { Remove-Item -LiteralPath $releaseVenv -Recurse -Force }
python -m venv --system-site-packages $releaseVenv
$releasePython = Join-Path $releaseVenv "Scripts\python.exe"
$wheel = (Get-ChildItem dist\*.whl | Select-Object -First 1).FullName
& $releasePython -m pip install --no-deps --force-reinstall $wheel
$env:SYZYGIARUM_EPHEMERIS = "$PWD\.cache\de440.bsp"
& $releasePython -m syzygiarum --version
& $releasePython -m syzygiarum month 0 | Select-Object -First 3
```

本机已完成验证时，Linux/macOS 上的等价操作是 `python -m venv`、`$releaseVenv/bin/python -m pip install --no-deps dist/*.whl`。提交前不要求工作区干净（因此上面加了 `--allow-dirty`）；创建 Release 前必须去掉它并确保检查通过。

### 3.4 提交、推送并等待 CI

```powershell
git add -A
git diff --cached --check
git diff --cached --stat
git commit -m "chore(release): vX.Y.Z"
git push origin main
gh run list --repo hamfreebird/calendarium-syzygiarum --workflow ci.yml --limit 3
```

注意：`git diff --cached --stat` 中不能出现 `.pypi_token`、`.env` 或任何密钥文件。`git add -A` 本身不会加入被忽略的文件，但每次仍需人工确认。CI 的 Python 3.11–3.13 必须全绿。若上述步骤改了核心计算，还应额外运行 `python scripts/validate_full_range.py` 并在 PR/发布说明中记录结果；该步骤耗时数分钟，不放在上传工作流内。

### 3.5 最终检查并从 `main` 创建 GitHub Release

确认本地 `main` 与 `origin/main` 一致、工作区干净，然后：

```powershell
python scripts/release_check.py --tag vX.Y.Z --dist-dir dist --check-pypi
gh release create "vX.Y.Z" `
  --repo hamfreebird/calendarium-syzygiarum `
  --target main `
  --title "calendarium-syzygiarum X.Y.Z" `
  --notes-file "docs/release-notes/X.Y.Z.md"
```

`gh release create` 会在 `main` 的当前提交上创建 `vX.Y.Z` 标签并发布 Release，从而触发 `publish.yml`。预发布版本可加 `--prerelease`，但同样必须满足版本与标签一致；本仓库首个版本不是预发布。

如果希望先人工检查 Release 正文，可先创建 `--draft` Release；只有点击 Publish 才会触发工作流。**不要另外手动推送同名标签再创建 Release**，避免触发两次或指向不同提交。

### 3.6 观察自动发布工作流

```powershell
gh run list --repo hamfreebird/calendarium-syzygiarum --workflow publish.yml --limit 3
gh run watch <run-id> --repo hamfreebird/calendarium-syzygiarum --exit-status
```

工作流依次执行：

1. 检出触发 Release 的标签提交，安装当前源码与测试/构建工具；
2. 下载并校验 DE440，运行 Ruff 与 pytest；
3. 在上传前运行 `release_check.py`：版本、标签、干净工作区、token 扫描、PyPI 版本未占用；
4. `python -m build` 生成一个 wheel 和一个 sdist；`twine check` 与 `release_check.py` 检查包内容，确认没有星历或密钥被误打包；
5. 通过 GitHub OIDC / PyPI Trusted Publishing 上传到 PyPI，并生成 PEP 740 证明；
6. `verify_pypi_release.py` 等待 PyPI 索引生效，确认 wheel/sdist 均在，再从 PyPI 强制安装同一版本并运行朔望历冒烟测试；
7. 把同一个 wheel/sdist 附加到触发本次发布的 GitHub Release（`--clobber` 只更新资产，不改 PyPI）。

任一步失败时，PyPI 发布步骤之后的步骤不会执行；按下一节处理。

### 3.7 发布后复核

工作流已经跑过自动验证；人工还应在提交记录中保存以下检查结果：

```powershell
python scripts/verify_pypi_release.py --version X.Y.Z --timeout 300 --install --ephemeris .cache\de440.bsp
gh release view "vX.Y.Z" --repo hamfreebird/calendarium-syzygiarum --json url,assets,tagName
python -m pip install --upgrade --index-url https://pypi.org/simple calendarium-syzygiarum==X.Y.Z
syzygiarum info
```

PyPI 项目页：<https://pypi.org/project/calendarium-syzygiarum/>。确认 README 渲染、PyPI 版本、Release 资产（wheel 与 `.tar.gz`）与 `CHANGELOG.md` 一致后，发布完成。

## 4. 失败、撤回与热修复

- **上传前失败**（测试、构建、`twine check`、`release_check.py`）：修复代码/配置，提交并推送，删掉尚未发布到 PyPI 的 GitHub Release 后重新创建 Release/标签（或者重新使用新版本）；不要修改已发布标签所指向的提交。
- **Trusted Publishing 身份被拒绝**：核对 PyPI 的 Trusted Publisher（首次发布时是 pending publisher）五项字段与 `publish.yml`、GitHub environment 完全一致：项目名、Owner、仓库名、`publish.yml`、`pypi`。如果修改了工作流文件名或 environment 名，必须同步修改 PyPI 配置。修复后可以重跑工作流；只要 PyPI 尚未收到任何文件，就不存在版本占用。
- **工作流上传前发现版本已在 PyPI**：说明该版本已被占用；绝不覆盖或重传。提升版本号重新发布。
- **上传部分成功**（例如 wheel 已到 PyPI、sdist 失败）：该版本号和 wheel 文件名已被占用，修复后提升 patch/预发布版本重新走全流程，不能依靠重跑同一版本补救。
- **PyPI 已发布但 GitHub 资产附加失败**：不影响已发布的 PyPI 包。不要删除 PyPI 版本；手工补传即可：

  ```powershell
  gh release upload "vX.Y.Z" dist/* --repo hamfreebird/calendarium-syzygiarum --clobber
  ```

- **发布后发现严重问题**：在 PyPI 的 Manage → Releases 页面将该版本 **Yank**（或使用 PyPI 的 yank API）；在 GitHub Release 写明原因和替代版本；然后发布修复版本。不要删除文件或重用版本号；不要依赖删除来“撤回”已经被下载的包。
- **凭据泄露或怀疑泄露**：自动发布不使用长期 PyPI token；如本地 `.pypi_token` 或任何手动 token 泄露，立即在 PyPI 撤销，并检查 Git 历史与构建物、写事故记录。GitHub OIDC 不需要保存静态 PyPI secret；如曾创建过不再使用的 GitHub secret，应立即删除。

## 5. 应急本地上传（仅在工作流不可用时）

先确保对应 Release 已存在、`main` 和标签提交一致，且本地构建/检查已通过。**不要**在此前已经手动上传成功后再次运行 `publish.yml`，因为它会因 PyPI 版本已存在而失败（这是预期的防重传保护）。

```powershell
$env:TWINE_USERNAME = "__token__"
$env:TWINE_PASSWORD = (Get-Content -LiteralPath .pypi_token -Raw).Trim()
try {
  python -m twine upload dist/*
} finally {
  Remove-Item Env:TWINE_PASSWORD
  Remove-Item Env:TWINE_USERNAME
}
python scripts/verify_pypi_release.py --version X.Y.Z --install --ephemeris .cache\de440.bsp
gh release upload "vX.Y.Z" dist/* --repo hamfreebird/calendarium-syzygiarum --clobber
```

不要把 `TWINE_PASSWORD` 写进命令参数、脚本、文档或终端标题；不要打印它。手工上传只解决“现在要发”的故障恢复，不替代常规 GitHub Release 流程。

## 6. 每次发布检查清单

- [ ] `main` 已同步，CI 绿色
- [ ] `_version.py`、`CITATION.cff`、`CHANGELOG.md`、`docs/release-notes/X.Y.Z.md` 一致
- [ ] 本地 `ruff`、`pytest`、`build`、`twine check`、`release_check.py --tag ... --dist-dir dist --check-pypi` 全部通过
- [ ] 干净环境安装 wheel 的冒烟测试通过
- [ ] 发布提交没有包含 `.pypi_token`、`.env` 或其他凭证
- [ ] PyPI Trusted Publisher（首次发布为 pending publisher）与 `publish.yml`、`pypi` environment 完全匹配
- [ ] 不再使用的 GitHub secret `PYPI_API_TOKEN` 已删除
- [ ] GitHub Release 于预期提交创建，标签为 `vX.Y.Z`
- [ ] `publish.yml` 绿色：PyPI 上传成功、PyPI 安装验证成功、Release 资产存在
- [ ] `pip install calendarium-syzygiarum==X.Y.Z` 在干净环境成功
- [ ] PyPI 页面、README 渲染、wheel/sdist 与 Release 资产一致
- [ ] 记录发布完成；把任何临时权限/令牌轮换情况告知维护者
