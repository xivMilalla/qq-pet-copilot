"""真机冒烟：验证好友列表空白自动重开（DeviceScenario.open_friend_list）。

用法（先停掉生产 QQPetCopilotEmulator.exe，同一模拟器只留一个控制器）：
    .venv/Scripts/python.exe tools/smoke_friend_list.py [--times 2]

流程：ensure_main_page -> open_friend_list -> 回主页面退出；
每一步打印日志，open_friend_list 内部会打「好友列表已加载」或
「好友列表空白（无好友项），返回重开 (n/3)」。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.scenario import CLICK_INTERVAL, DeviceScenario, MainPageLost  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--times', type=int, default=2, help='打开-关闭好友列表的轮数')
    args = parser.parse_args()

    scen = DeviceScenario()
    try:
        scen.ensure_main_page()
    except MainPageLost as exc:
        print(f'[FAIL] 冷启动不在主页面: {exc}')
        return 1

    ok = 0
    for i in range(1, args.times + 1):
        print(f'--- 第 {i}/{args.times} 轮：打开好友列表 ---')
        try:
            scen.open_friend_list()
            ok += 1
        except RuntimeError as exc:
            print(f'[FAIL] {exc}')
        # 关掉面板回主页面，准备下一轮
        scen.go_back()
        time.sleep(CLICK_INTERVAL)
        try:
            scen.ensure_main_page()
        except MainPageLost as exc:
            print(f'[FAIL] 关闭好友列表后回不到主页面: {exc}')
            return 1
    print(f'[DONE] {ok}/{args.times} 轮打开成功')
    return 0 if ok == args.times else 1


if __name__ == '__main__':
    sys.exit(main())
