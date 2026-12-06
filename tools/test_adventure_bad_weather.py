"""无设备验证冒险"天色不对"跳过逻辑（轮询窗口 / 召回不计次 / batch 兜底）。

    .venv\\Scripts\\python.exe tools\\test_adventure_bad_weather.py

覆盖：
1. 第二句在第 3 次轮询才出现 -> 能召回，点击坐标加回下半屏纵偏移
2. 窗口内始终没有第二句 -> 不召回，轮询次数约等于 窗口/步长
3. 命中「天色不对」但「召回」晚一帧渲染 -> 在剩余窗口内重试后仍能召回
4. 被召回的场次不计次：连续召回后真正跑完一场才 +1
5. 连续召回达 BAD_WEATHER_RETRY_LIMIT 次 -> 回主页面、返回 True、不计次
6. batch <= 0 -> 按 ADVENTURE_BATCH 兜底并打日志（不再静默禁用当天冒险）

全部用桩替换截图/OCR/进度/日志，不连设备、不碰 runs/*.json。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

import scenarios.adventure as adv  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(('  ok   ' if cond else '  FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


class Clock:
    """虚拟时钟：sleep 推进 monotonic，轮询循环不会真的等待。"""

    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += max(0.0, float(seconds))


class FakeScreen:
    """截图桩：recall_bad_weather 会切 screen[half_y:, :]，需要真数组。"""

    def __new__(cls):
        return np.zeros((1280, 720, 3), dtype=np.uint8)


def make_scen(**attrs) -> adv.AdventureScenario:
    """绕过 __init__（不连设备、不读配置），只带逻辑需要的属性。"""
    s = adv.AdventureScenario.__new__(adv.AdventureScenario)
    s.dev = None
    s.defer_wait = False
    s.pending = None
    s._after_pending_go_out_at = 0
    s.times_per_day = 1
    s.skip_bad_weather = True
    s.skip_bad_weather_wait = 10
    s.batch = 12
    s.adv_type = '附近走走'
    s.clicks = []
    s.screen = lambda: FakeScreen()
    s.click = lambda x, y: s.clicks.append((x, y))
    for key, value in attrs.items():
        setattr(s, key, value)
    return s


def patch_ocr(frames: list[list[tuple]]) -> dict:
    """按调用次数返回预置 OCR 结果，多出的调用重复最后一帧。"""
    calls = {'n': 0}

    def fake_ocr(_crop):
        idx = min(calls['n'], len(frames) - 1)
        calls['n'] += 1
        return list(frames[idx])

    adv.ocr_texts = fake_ocr
    return calls


def run_case(sequence, max_times=1, batch=12, times_per_day=1):
    """跑一遍 run()，返回 (结果, 记录)。sequence 是 do_adventure 的返回值序列。"""
    s = make_scen(times_per_day=times_per_day, batch=batch)
    seq = list(sequence)
    rec = {'dispatch': 0, 'saved': [], 'cross': [], 'logs': [], 'home': 0}

    def do_adventure():
        rec['dispatch'] += 1
        return seq.pop(0) if seq else False

    s.do_adventure = do_adventure
    s._next_adventure_ready = lambda after_recall=False: None
    s.ensure_main_page = lambda: rec.__setitem__('home', rec['home'] + 1)
    s.goto_adventure = lambda: None
    s.see = lambda name, *a, **k: None
    adv.load_progress = lambda _f: ('2026-12-06', 0, [])
    adv.save_progress = lambda _f, _day, done, _hist: rec['saved'].append(done)
    adv.log_history = lambda _h, _t: None
    adv.count_cross = lambda name: rec['cross'].append(name)
    adv.log = lambda msg: rec['logs'].append(msg)
    result = s.run(max_times=max_times, max_rounds=0, batch=batch)
    return result, rec


def case_hit_third_poll() -> None:
    print('[1] 第二句第 3 次轮询才出现')
    s = make_scen()
    clock = Clock()
    real_time = adv.time
    adv.time = clock
    try:
        frames = [
            [('冒险中', 450, 100, 0.9)],
            [('正在冒险', 170, 200, 0.9), ('剩余00:00:40', 620, 233, 0.9)],
            [('出门了，这次会遇到什么事情呢?', 353, 100, 0.9),
             ('天色不对', 100, 200, 0.9),
             ('召回', 500, 300, 0.9)],
        ]
        patch_ocr(frames)
        seen = {'confirm': 0}

        def see(name, *a, **k):
            if name == 'adventure_recall_confirm':
                seen['confirm'] += 1
                return (500, 700) if seen['confirm'] == 1 else None
            return None

        s.see = see
        got = s.recall_bad_weather()
        check(got is True, '窗口内命中后召回成功')
        check(s.clicks[0] == (500, 640 + 300),
              f'点击的是「召回」({s.clicks[0]})，且纵坐标加回下半屏偏移')
        check(clock.t <= 10, f'命中即停，未跑满窗口（t={clock.t:g}s）')
    finally:
        adv.time = real_time


def case_no_hit() -> None:
    print('[2] 窗口内始终没有第二句')
    s = make_scen()
    clock = Clock()
    real_time = adv.time
    adv.time = clock
    try:
        calls = patch_ocr([[('冒险中', 450, 100, 0.9), ('正在冒险', 170, 200, 0.9)]])
        got = s.recall_bad_weather()
        check(got is False, '不召回，照常冒险')
        check(not s.clicks, '没有产生任何点击')
        check(calls['n'] == 11, f'10 秒窗口 1 秒步长 -> 轮询 {calls["n"]} 次（期望 11）')
    finally:
        adv.time = real_time


def case_recall_button_late() -> None:
    print('[3] 「召回」按钮比第二句晚一帧')
    s = make_scen()
    clock = Clock()
    real_time = adv.time
    adv.time = clock
    try:
        frames = [
            [('天色不对', 100, 200, 0.9)],
            [('天色不对', 100, 200, 0.9), ('召回', 500, 300, 0.9)],
        ]
        calls = patch_ocr(frames)
        seen = {'confirm': 0}

        def see(name, *a, **k):
            if name == 'adventure_recall_confirm':
                seen['confirm'] += 1
                return (500, 700) if seen['confirm'] == 1 else None
            return None

        s.see = see
        got = s.recall_bad_weather()
        check(got is True, '按钮晚一帧仍能召回成功（不抛异常）')
        check(calls['n'] >= 2, '命中后继续轮询找按钮')
    finally:
        adv.time = real_time


def case_recall_not_counted() -> None:
    print('[4] 召回不计次，跑完一场才 +1')
    result, rec = run_case([True, True, True, False], max_times=1, batch=12)
    check(result is True, 'run() 返回 True')
    check(rec['dispatch'] == 4, f'派出 4 场（3 次召回 + 1 次完成），实际 {rec["dispatch"]}')
    check(rec['saved'] == [1], f'只计 1 次冒险，save_progress 记录 {rec["saved"]}')
    check(rec['cross'] == [], '召回没有走 count_cross')


def case_streak_limit() -> None:
    print('[5] 连续召回触顶')
    result, rec = run_case([True] * 8, max_times=5, batch=12)
    check(result is True, 'run() 返回 True（不标「当天不可继续」）')
    check(rec['dispatch'] == adv.BAD_WEATHER_RETRY_LIMIT,
          f'连续召回 {rec["dispatch"]} 次后停下')
    check(rec['saved'] == [], '触顶时没有计次')
    check(rec['home'] >= 1, '触顶后回主页面')


def case_batch_zero() -> None:
    print('[6] batch=0 兜底')
    result, rec = run_case([False], max_times=1, batch=0)
    check(result is True, 'run() 正常跑完一场')
    check(rec['dispatch'] == 1, f'兜底为 12 后仍会派冒险，实际 {rec["dispatch"]}')
    check(rec['saved'] == [1], f'计 1 次，记录 {rec["saved"]}')
    check(any('无效' in line and '12' in line for line in rec['logs']),
          f'打出兜底日志：{[x for x in rec["logs"] if "无效" in x]}')


def main() -> int:
    case_hit_third_poll()
    case_no_hit()
    case_recall_button_late()
    case_recall_not_counted()
    case_streak_limit()
    case_batch_zero()
    print()
    if FAILS:
        print(f'失败 {len(FAILS)} 项：')
        for item in FAILS:
            print(' - ' + item)
        return 1
    print('全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
