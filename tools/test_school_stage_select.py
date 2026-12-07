# -*- coding: utf-8 -*-
"""离线测试「学园选择页」的判定与自动选学园逻辑（不需要设备）。

背景：真机（Android 14）点「宠物学园」直接进选课面板；部分模拟器（MuMu/Android 12）
会先列出四个学园（初级/中级/高级/进修学院，已毕业带对勾、未解锁带锁），
需要再点当前阶段才进面板。本测试用桩化 OCR 帧覆盖：

1. 真机帧（面板直开）→ 不触发选学园
2. 模拟器选择页 → 点当前学园进面板
3. 选课面板帧（含多个学园名 + 学分/年级/用时）→ 判为 panel，不能误点学园
4. 上课中面板帧（没有「去上课」按钮）→ 仍判为 panel
5. current_school 首选错误（点到已毕业学园）→ 回退下一个
6. 全部学园都进不去 → 抛 RuntimeError
7. 选择页 OCR 只读出 1 个学园名 → 不误判为选择页

运行：.venv/Scripts/python.exe tools/test_school_stage_select.py
"""
import importlib.util
import os
import sys
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.ocr import find_text as real_find_text  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    'school_under_test', os.path.join(ROOT, 'scenarios', 'school.py')
)
school = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(school)

SCREEN = np.zeros((1600, 900, 3), dtype=np.uint8)

# OCR 帧：(文字, 中心x, 中心y, 置信度)
FRAME_REAL_DEVICE = [
    ('初级学园 5年级', 300, 300, 0.98),
    ('障碍挑战课', 150, 570, 0.97),
    ('机器人拆解课', 300, 570, 0.97),
    ('舞台表演课', 450, 570, 0.97),
    ('去上课', 300, 900, 0.99),
    ('学分 +20点', 150, 800, 0.96),
    ('升3年级条件', 300, 1000, 0.95),
]

FRAME_SELECTOR = [
    ('宠物学园', 300, 100, 0.98),
    ('力量 120', 150, 200, 0.95),
    ('初级学园', 200, 300, 0.97),
    ('中级学园', 200, 500, 0.97),
    ('高级学园', 200, 700, 0.96),
    ('进修学院', 200, 900, 0.96),
]

FRAME_PANEL = [
    ('初级学园', 300, 60, 0.97),
    ('中级学园 2年级', 300, 470, 0.97),
    ('障碍挑战课', 150, 570, 0.96),
    ('用时：20分钟', 150, 620, 0.96),
    ('学分 +20点', 150, 800, 0.96),
    ('升3年级条件', 300, 1000, 0.95),
    ('高级学园', 400, 380, 0.95),
    ('进修学院', 400, 680, 0.94),
]

# 上课中的选课面板：没有「去上课」，只有「出门中，请结束后再来」
FRAME_BUSY_PANEL = FRAME_PANEL + [('出门中，请结束后再来', 300, 850, 0.95)]

FRAME_SINGLE_NAME = [
    ('宠物学园', 300, 100, 0.98),
    ('初级学园', 200, 300, 0.97),
]

# 点到「已毕业」的学园后弹出的毕业寄语（没有学园名，_page_state 判为 unknown）
FRAME_DIALOG = [
    ('希望你能继续努力，下一站我们中级学园', 300, 700, 0.95),
]


class FakeTime:
    """假时钟：sleep 只推进 monotonic，避免测试真等 8 秒。"""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Harness:
    def __init__(self, frame, current=None):
        self.frame = frame
        self.current = current
        self.saved = None
        self.clicks = []
        self.backs = 0
        self.click_map = {}  # (x, y) -> 点击后切换到的帧；不在表里则停留原帧
        self.school_start_visible = False

    def on_click(self, x, y, *args, **kwargs):
        self.clicks.append((x, y))
        target = self.click_map.get((x, y))
        if target is not None:
            self.frame = target

    def on_see(self, name, screen=None, source=None):
        if name == 'school_start' and self.school_start_visible:
            return (0, 0, 1.0)
        return None

    def on_back(self):
        self.backs += 1
        return True


def make_scenario(harness):
    scen = school.SchoolScenario.__new__(school.SchoolScenario)
    scen.attribute = '力量'
    scen._graduated_once = False
    scen.screen = lambda: SCREEN
    scen.see = harness.on_see
    scen.click = harness.on_click
    scen.go_back = harness.on_back
    scen.dev = types.SimpleNamespace(hierarchy=lambda: object())
    return scen


def patch_module(harness, fake_time):
    school.ocr_texts = lambda screen: list(harness.frame)
    school.find_text = real_find_text
    school.log = lambda *a, **k: None
    school.time = fake_time
    school.get_current_school = lambda: harness.current
    school.set_current_school = lambda name: setattr(harness, 'saved', name)


def run_case(name, harness):
    fake = FakeTime()
    patch_module(harness, fake)
    scen = make_scenario(harness)
    try:
        result = scen._enter_stage_from_selector()
    except RuntimeError as exc:
        result = exc
    print(f'[{name}] result={result!r} clicks={harness.clicks} backs={harness.backs} saved={harness.saved}')
    return result


def _page_state(scen_harness):
    fake = FakeTime()
    patch_module(scen_harness, fake)
    scen = make_scenario(scen_harness)
    return scen._page_state()


def main() -> int:
    failures = []

    # 0. _page_state 三态判定
    state_real = _page_state(Harness(list(FRAME_REAL_DEVICE)))
    state_selector = _page_state(Harness(list(FRAME_SELECTOR)))
    state_panel = _page_state(Harness(list(FRAME_PANEL)))
    state_single = _page_state(Harness(list(FRAME_SINGLE_NAME)))
    print(f'[page_state] real={state_real} selector={state_selector} '
          f'panel={state_panel} single={state_single}')
    if state_real != 'panel':
        failures.append(f'真机帧应判为 panel，实际 {state_real}')
    if state_selector != 'selector':
        failures.append(f'选择页帧应判为 selector，实际 {state_selector}')
    if state_panel != 'panel':
        failures.append(f'选课面板帧应判为 panel，实际 {state_panel}')
    if state_single != 'unknown':
        failures.append(f'单学园名帧应判为 unknown，实际 {state_single}')

    # 1. 真机：school_start 已可见，不应点任何学园
    h = Harness(list(FRAME_REAL_DEVICE))
    h.school_start_visible = True
    result = run_case('真机直开面板', h)
    if result is not True or h.clicks:
        failures.append('真机分支不应点击学园')

    # 2. 选择页：按 进修→高级→中级 从高到低探测，未解锁的点不动，中级进面板
    #    （点的是 OCR 学园名标签本身；已毕业的低阶段留到最后，避免弹毕业寄语遮挡）
    h = Harness(list(FRAME_SELECTOR))
    h.click_map[(200, 500)] = list(FRAME_PANEL)     # 中级学园：进面板
    result = run_case('选择页回退', h)
    if result is not True or h.saved != '中级学园':
        failures.append(f'应回退到中级学园并进入面板，实际 {result!r} saved={h.saved}')
    if h.clicks != [(200, 900), (200, 700), (200, 500)]:
        failures.append(f'应从高到低点击学园名，实际 clicks={h.clicks}')

    # 3. current_school 命中：首选即成功
    h = Harness(list(FRAME_SELECTOR), current='中级学园')
    h.click_map[(200, 500)] = list(FRAME_PANEL)
    result = run_case('current_school 首选', h)
    if result is not True or h.clicks != [(200, 500)]:
        failures.append(f'应优先点 current_school，实际 clicks={h.clicks}')

    # 4. 选课面板（含多个学园名）不能误点学园
    h = Harness(list(FRAME_PANEL))
    result = run_case('选课面板不误点', h)
    if result is not True or h.clicks:
        failures.append('已在选课面板时不应再点学园')

    # 5. 上课中面板（无「去上课」）
    h = Harness(list(FRAME_BUSY_PANEL))
    result = run_case('上课中面板', h)
    if result is not True or h.clicks:
        failures.append('上课中面板不应点学园')

    # 6. 全部失败 → RuntimeError
    h = Harness(list(FRAME_SELECTOR))
    result = run_case('全部失败', h)
    if not isinstance(result, RuntimeError) or '未找到可进入的学园' not in str(result):
        failures.append(f'全部失败应抛 RuntimeError，实际 {result!r}')

    # 7. 只读出 1 个学园名 → 不触发选择流程
    h = Harness(list(FRAME_SINGLE_NAME))
    result = run_case('漏读单名', h)
    if result is not False or h.clicks:
        failures.append(f'单学园名时不应进入选择流程，实际 {result!r}')

    # 8. 点出「毕业寄语」弹窗时：按返回关闭，回不到选择页就报错中止（不盲点）
    h = Harness(list(FRAME_SELECTOR))
    h.click_map[(200, 900)] = list(FRAME_DIALOG)
    result = run_case('毕业弹窗保护', h)
    if (not isinstance(result, RuntimeError)
            or '关闭弹窗后未回到选择页' not in str(result)):
        failures.append(f'弹出毕业寄语后应中止，实际 {result!r}')
    if h.backs != 1:
        failures.append(f'弹窗出现后应按一次返回，实际 backs={h.backs}')

    if failures:
        print('\n[FAIL] ' + '；'.join(failures))
        return 1
    print('\n[PASS] 学园选择页判定与自动选学园 8 组用例全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
