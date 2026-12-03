# A-Lang v0.17.3

**主题：从「一个 Python 包」变成「一个能装、能双击启动的应用」。**

v0.17.2 解决了「有没有云端能力、有没有界面」；本版本解决最后一公里的**交付与启动**：
一条命令装好、双击就能开工作台、端口冲突不再报错。

---

## 一、本次变更

### 1. 一键安装脚本（Release 附件可直接下载使用）

| 脚本 | 平台 | 说明 |
|---|---|---|
| `install.sh` | macOS / Linux / WSL / Git Bash | 中文提示，四级回退：默认源 → 官方 PyPI → 本地 wheel → 源码可编辑安装 |
| `install.cmd` | Windows（可双击） | 同样三级回退；`/studio` 装完直接启动，`/verify` 只体检，`/offline` 只用本地 wheel |

两个脚本都会：探测 Python → 校验 ≥ 3.10 → 安装/升级 → **真实 import 校验** →
打印下一步命令。失败时给出具体动作（换源、离线 wheel、手动命令），不吞错误。

> `install.cmd` 的提示语是英文。这是刻意的工程取舍：cmd.exe 按系统 OEM 代码页逐字节解析
> 批处理文件，批处理内写 UTF-8 中文会**破坏命令解析**——实测报错形如
> `'.exe' 不是内部或外部命令`。中文说明放在 README 与 `install.sh` 中，功能完全一致。

### 2. 应用入口 `alang-studio`（真正的桌面启动层）

```bash
alang-studio                 # 启动工作台
alang-studio --port 9000     # 指定端口
alang-studio --no-browser    # 不自动开浏览器
alang-studio --version       # 打印版本
```

新增 `alang/launcher.py`，补齐 `serve()` 缺少的桌面场景能力：

- **端口自愈**：8000 被占用时自动向上找空端口（最多 30 个），并明确告知「已改用 xxxx」，
  而不是抛出 `OSError: [WinError 10048]`。
- **友好失败**：Python 版本过低、模块加载失败、端口全占、权限不足，均给出人话提示与下一步。
- **优雅退出**：Ctrl+C / 关窗口后释放端口，不残留进程。

同时新增命令行入口声明（`[project.scripts]`）：`alang` 与 `alang-studio`，装完即在 PATH 中可用。

### 3. 双击启动文件

| 文件 | 平台 |
|---|---|
| `A-Lang-Studio.cmd` | Windows 双击（自动定位解释器，未安装时提示先跑 install.cmd） |
| `A-Lang-Studio.command` | macOS 双击（首次需 `chmod +x`） |

---

## 二、安装

```bash
# A. 一键脚本（推荐给非命令行用户）
bash scripts/install.sh          # macOS/Linux/WSL
scripts\install.cmd              # Windows（或直接双击）

# B. pip
pip install alang-dsl

# C. 离线：下载本 Release 的 wheel
pip install ./alang_dsl-0.17.3-py3-none-any.whl
```

## 三、验证

```bash
python -c "import alang; print(alang.__version__)"   # 0.17.3
alang-studio --version                               # A-Lang 0.17.3 (Python 3.x)
alang-studio --port 18765 --no-browser                # 浏览器访问 http://127.0.0.1:18765/
```

## 四、本版本实测记录

| 项目 | 结果 |
|---|---|
| 全量 smoke | 21 套中 **18 套通过**；失败 3 套（`v04/v05/v06`）为**既有**外置评测中心 `core` 依赖缺失，非本次引入 |
| `install.sh` 联网路径 | 干净目录 + 新建 venv 实测：安装 → 校验 → 提示下一步，全程通过 |
| `install.sh --offline` | 第二个 venv 实测：从本地 0.17.3 wheel 安装成功并 import 校验通过 |
| `alang-studio` 端到端 | 后台启动 → `GET /api/health` 返回 `{"ok": true, "version": "0.17.3"}` → 首页含 8 个面板 → 正常停止 |
| 端口自愈 | 占用 18767 后自动选择 18768；释放后回到 18767 |
| wheel 入口点 | `entry_points.txt` 含 `alang` 与 `alang-studio` 两个 console_scripts |

## 五、附件 SHA256

| 文件 | SHA256 |
|---|---|
| `alang_dsl-0.17.3-py3-none-any.whl` | `d7738a9ea0169aca83fcdebea857fc232ccb5b3d8e7223cd975aeb87a8dc6177` |
| `alang_dsl-0.17.3.tar.gz` | `794e6b2204f308ddad15b73f911c274ba711ff51c5232b87ff620393f89ae2e0` |
| `install.sh` | `8e33455d5bf0679c2ad64c6e3c1c73a762ea9140c49cc056ab059e5193a22508` |
| `install.cmd` | `22205eff6d7e0432563dcadb29d487ee7eb61b0f388297fa3198a8f62ff6ecae` |

## 六、已知边界（如实说明）

- 「双击即用」仍是**浏览器形态的本地面板**，不是打包好的 `.exe` 单文件应用；用户机器仍需有
  Python 3.10+。要免 Python，需另做 PyInstaller 打包（未在本版本范围内）。
- `install.cmd` 提示语为英文（原因见上）。
- `A-Lang-Studio.command` 在 macOS 上首次运行可能需要 `chmod +x` 或右键「打开」绕过 Gatekeeper。
- 未做多实例互斥：同机重复双击会各起一个服务（端口自动顺延，不会冲突）。
- PyPI 下载统计含镜像同步与自动化请求，不等同真实用户数。

## 七、许可证

MIT。
