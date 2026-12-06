"""无设备单测：打开好友列表时面板空白 -> 返回一页重开（DeviceScenario.open_friend_list）。

覆盖 2026-12 实测问题：点"好友"后面板偶发弹出但列表没有数据（空白），旧实现
click_until_gone_or_see 会反复猛点"好友"入口，10 次后抛
「打开好友列表: 重试 10 次仍未出现 visit」，还可能被上层当成异常去重启模拟器。

运行（无需设备/模拟器，不读写 runs/*.json）：
    .venv/Scripts/python.exe tools/test_friend_list_reopen.py
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import scenario as scenario_mod  # noqa: E402
from src.scenario import DeviceScenario  # noqa: E402

VISIT_HIT = (540, 800, 1.0)
ENTRY_HIT = (818, 1038, 1.0)
FRIEND_ITEM_XPATH = '//*[starts-with(@content-desc, "好友 ")]'


class _Clock:
    """假时钟：sleep 推进时间，monotonic 读它。"""

    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))

    def monotonic(self) -> float:
        return self.now


class _ClockPatcher:
    """把 scenario 模块里的 time.sleep / time.monotonic 换成假时钟（退出时恢复）。

    time 是共享模块，patch 的是 scenario_mod.time 上的属性，只影响本进程本次运行。
    """

    def __init__(self):
        self.clock = _Clock()

    def __enter__(self):
        self._orig_sleep = scenario_mod.time.sleep
        self._orig_monotonic = getattr(scenario_mod.time, 'monotonic', None)
        scenario_mod.time.sleep = self.clock.sleep
        scenario_mod.time.monotonic = self.clock.monotonic
        return self

    def __exit__(self, *exc):
        scenario_mod.time.sleep = self._orig_sleep
        if self._orig_monotonic is not None:
            scenario_mod.time.monotonic = self._orig_monotonic
        return False


class FakeDevice:
    """好友面板：hierarchy 返回固定快照；find_xpath_all 查"好友 xxx"行。"""

    def __init__(self, scen: 'FriendListScenario'):
        self.scen = scen

    def hierarchy(self):
        return 'SOURCE'

    def find_xpath_all(self, xpath, source=None):
        assert xpath == FRIEND_ITEM_XPATH, f'意外的 xpath: {xpath}'
        return self.scen.friend_rows()


class FriendListScenario(DeviceScenario):
    """delays[n] = 第 n+1 次打开面板后列表要过多少秒才加载出来（inf = 永远空白）。"""

    def __init__(self, delays: list[float], panel_open: bool = False):
        self.delays = list(delays)
        self.panel_open = panel_open
        self.opened = 0
        self.open_at = 0.0
        self.clicks: list[tuple[int, int]] = []
        self.backs = 0
        self.source_calls = 0
        self._clock = None  # 由用例在 _ClockPatcher 内注入
        self.dev = FakeDevice(self)

    # ---- 状态 ----

    def _elapsed(self) -> float:
        return self._clock.monotonic() - self.open_at if self._clock else 1e9

    def _loaded(self) -> bool:
        if not self.panel_open or self.opened == 0:
            return False
        return self._elapsed() >= self.delays[self.opened - 1]

    def friend_rows(self):
        self.source_calls += 1
        return ['好友 月的'] if self._loaded() else []

    def see(self, key, screen=None, source=None):
        if key == 'visit':
            return VISIT_HIT if self._loaded() else None
        if key == 'visit_friends':
            return None if self.panel_open else ENTRY_HIT
        raise AssertionError(f'未预期的 locator: {key}')

    # ---- 动作 ----

    def click(self, x, y):
        self.clicks.append((x, y))
        if not self.panel_open:
            self.panel_open = True
            self.opened += 1
            self.open_at = self._clock.monotonic()

    def go_back(self, screen=None, source=None):
        self.backs += 1
        self.panel_open = False
        return True


def _make(delays, panel_open=False):
    scen = FriendListScenario(delays, panel_open=panel_open)
    patcher = _ClockPatcher()
    return scen, patcher


def _run(scen, patcher, logs):
    orig_log = scenario_mod.log
    scenario_mod.log = logs.append
    try:
        with patcher:
            scen._clock = patcher.clock
            scen.open_friend_list()
    finally:
        scenario_mod.log = orig_log


def case_normal() -> None:
    """列表立刻加载：不返回、只点一次入口。"""
    scen, patcher = _make([0.0])
    logs: list[str] = []
    _run(scen, patcher, logs)
    assert scen.backs == 0, f'正常路径不应返回，实际 {scen.backs} 次'
    assert scen.clicks == [ENTRY_HIT[:2]], f'入口应只点 1 次，实际 {scen.clicks}'
    assert any('好友列表已加载' in line for line in logs), logs


def case_blank_then_ok() -> None:
    """第一次空白 -> 返回 1 次 -> 重开后加载成功。"""
    scen, patcher = _make([float('inf'), 0.0])
    logs: list[str] = []
    _run(scen, patcher, logs)
    assert scen.backs == 1, f'应返回 1 次，实际 {scen.backs} 次'
    assert len(scen.clicks) == 2, f'应点 2 次入口（首次 + 重开），实际 {scen.clicks}'
    assert any('好友列表空白（无好友项），返回重开 (1/3)' in line for line in logs), logs
    assert any('好友列表已加载' in line for line in logs), logs


def case_always_blank() -> None:
    """连续 3 次空白：返回 2 次后抛 RuntimeError。"""
    scen, patcher = _make([float('inf'), float('inf'), float('inf')])
    logs: list[str] = []
    try:
        _run(scen, patcher, logs)
    except RuntimeError as exc:
        assert '连续 3 次打开好友列表均为空白' in str(exc), exc
    else:
        raise AssertionError('连续空白应抛 RuntimeError')
    assert scen.backs == 2, f'3 次尝试之间应返回 2 次，实际 {scen.backs} 次'


def case_already_in_blank_panel() -> None:
    """已经在空白面板里（入口按钮不可见）：仍应返回一页后重开成功。"""
    scen, patcher = _make([float('inf'), 0.0], panel_open=True)
    scen.opened = 1
    scen.open_at = 0.0
    logs: list[str] = []
    _run(scen, patcher, logs)
    assert scen.backs == 1, f'应返回 1 次，实际 {scen.backs} 次'
    assert len(scen.clicks) == 1, f'面板内不应再点入口，实际 {scen.clicks}'
    assert any('好友列表空白' in line for line in logs), logs


def case_slow_load_not_blank() -> None:
    """2.5 秒才加载出来（慢加载）：判定为已加载，不误报空白。"""
    scen, patcher = _make([2.5])
    logs: list[str] = []
    _run(scen, patcher, logs)
    assert scen.backs == 0, f'慢加载不应返回，实际 {scen.backs} 次'
    assert any('好友列表已加载' in line for line in logs), logs


def main() -> int:
    cases = [
        ('正常：列表立刻加载，零返回', case_normal),
        ('空白一次后重开成功', case_blank_then_ok),
        ('连续 3 次空白抛错', case_always_blank),
        ('已在空白面板内：返回一页重开', case_already_in_blank_panel),
        ('慢加载不误判空白', case_slow_load_not_blank),
    ]
    failed = 0
    for title, fn in cases:
        try:
            fn()
            print(f'[PASS] {title}')
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f'[FAIL] {title}: {type(exc).__name__}: {exc}')
    if failed:
        print(f'{failed} 个用例失败')
        return 1
    print('全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
