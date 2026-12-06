"""真机冒烟：验证回主页面守卫在"前台已不在手机 QQ 内"时的表现（不发返回、立即抛错）。

仅用于人工验证，跑完会把模拟器恢复到 QQ 宠物页：
    .venv/Scripts/python.exe tools/smoke_main_page_guard.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import find_adb, load_config  # noqa: E402
from src.opener import open_pet_page  # noqa: E402
from src.scenario import DeviceScenario, MainPageLost  # noqa: E402


def adb(adb_path: str, serial: str, *args: str) -> str:
    proc = subprocess.run([adb_path, '-s', serial, *args], capture_output=True, timeout=60)
    return proc.stdout.decode('utf-8', 'replace').strip()


def main() -> int:
    cfg = load_config()
    adb_path = find_adb(cfg.adb.path)
    serial = cfg.adb.device_serial
    print(f'设备 {serial}，adb {adb_path}')

    scen = DeviceScenario()
    pkg, act = scen.foreground_app()
    print(f'当前前台: {pkg}/{act}')

    # 人为制造"不在宠物页"：按 HOME 回桌面（模拟返回过快的终态）
    adb(adb_path, serial, 'shell', 'input', 'keyevent', 'KEYCODE_HOME')
    time.sleep(2.0)
    pkg, act = scen.foreground_app()
    print(f'按 HOME 后前台: {pkg}/{act}')

    t0 = time.monotonic()
    try:
        scen.ensure_main_page()
    except MainPageLost as e:
        elapsed = time.monotonic() - t0
        print(f'✓ 守卫生效：{e}（{elapsed:.1f}s，未按返回）')
        ok = True
    except Exception as e:  # noqa: BLE001
        print(f'✗ 未按预期抛 MainPageLost: {type(e).__name__}: {e}')
        ok = False
    else:
        print('✗ 前台是桌面却成功返回主页面（不应发生）')
        ok = False

    print('恢复宠物页...')
    try:
        open_pet_page(serial=serial, adb_path=adb_path)
    except Exception as e:  # noqa: BLE001
        print(f'恢复宠物页失败: {e}')
        ok = False
    time.sleep(3.0)
    pkg, act = scen.foreground_app()
    print(f'恢复后前台: {pkg}/{act}')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
