# 本地开发环境（Windows）

本文记录在 Windows 上从源码跑起来的最小步骤，便于后续改代码与自测。

## 1. 准备

- Python 3.12（`py -3.12 --version` 可验证）
- 一个可用的模拟器（MuMu 为例）与已登录的 QQ 9.3.25+
- 把模拟器的 adb 调试打开，确认 `adb devices` 能看到 `IP:5555`

## 2. 创建虚拟环境并安装依赖

```powershell
uv venv --python 3.12 .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
```

## 3. 下载运行期资源

```powershell
.\.venv\Scripts\python.exe tools\fetch_scrcpy.py
.\.venv\Scripts\python.exe tools\fetch_minitouch.py
.\.venv\Scripts\python.exe tools\fetch_ocr_models.py
# 仅在 scheme 直开失败、需要走 frida 兜底时才要：
.\.venv\Scripts\python.exe tools\fetch_frida_server.py
```

资源分别落在 `resources\` 与 `runs\models\`，均已被 `.gitignore` 忽略。

## 4. 配置

复制 `config.example.yaml` 为 `config.yaml`，重点改：

| 键 | 说明 |
| --- | --- |
| `adb.path` | 源码运行用 `resources/scrcpy-win64/adb.exe`；打包版用自带 adb |
| `adb.device_serial` | 形如 `192.168.1.20:5555`，**只写 `IP:端口`**，不要带「（机型）」后缀 |
| `control.method` | 模拟器推荐 `minitouch`，失败会自动回退 `injectInputEvent` |
| `emulator.path` | 模拟器安装目录，`recover.emulator_restart_cmd` 里会用到 |
| `recover.emulator_restart_cmd` | 例如 `"…\MuMuManager.exe" control -v 1 -ver 12 restart`，`-v` 是实例索引 |

## 5. 运行

```powershell
.\.venv\Scripts\python.exe main.py --emulator
```

自检：日志出现 `scrcpy 窗口已嵌入`，点「连接测试」能看到 OCR / 控件树耗时。

## 6. 注意事项

- **同一台模拟器只能有一个控制器在跑**：测试前先退出打包版（`QQPetCopilotEmulator.exe`），否则两边抢同一个 adb/u2 连接。
- `config.yaml`、`runs/`、`resources/`、`.venv/` 都被忽略，别把它们提交进仓库。
- 改动前先读 `AGENTS.md` 对应模块说明；改完至少跑 `python -m compileall src scenarios main.py`。