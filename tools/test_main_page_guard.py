"""无设备单测：回主页面的三道守卫（MainPageLost）与"轻量重开宠物页优先于重启设备"。

覆盖 2026-12 修复的问题：主页面识别不到时旧实现会在 5 秒内连按 10 次返回，
一路从宠物页退到 QQ 主界面乃至安卓桌面，随后被当成调度异常走了重启模拟器。

运行（无需设备/模拟器，不读写 runs/*.json）：
    .venv/Scripts/python.exe tools/test_main_page_guard.py
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scenarios.runner as runner_mod  # noqa: E402
from scenarios.runner import PET_REOPEN_LIMIT, Runner, ScenarioFailed  # noqa: E402
from src import scenario as scenario_mod  # noqa: E402
from src.scenario import DeviceScenario, MainPageLost  # noqa: E402

QQ = 'com.tencent.mobileqq'


class _FakeProc:
    returncode = 0
    stdout = b''


class FakeAdb:
    """adb 桩：dumpsys 输出可配置，其他命令一律成功。"""

    def __init__(self, dumpsys: str = ''):
        self.dumpsys = dumpsys
        self.calls: list[tuple] = []

    def _run(self, *args, check=True):
        self.calls.append(args)
        proc = _FakeProc()
        if args[:2] == ('shell', 'dumpsys'):
            proc.stdout = self.dumpsys.encode('utf-8')
        return proc


class FakeDevice:
    """设备桩：app_current 可配置（None 表示行为跟真实 u2 一样抛异常）。"""

    def __init__(self, pkg: str | None = QQ, dumpsys: str = ''):
        self.adb = FakeAdb(dumpsys)

        def app_current():
            if pkg is None:
                raise RuntimeError('u2 连接断开')
            return {'package': pkg, 'activity': '.activity.SplashActivity'}

        self.d = types.SimpleNamespace(app_current=app_current)


class GuardedScenario(DeviceScenario):
    """按预设序列返回 main_sign 命中结果，记录返回次数与 sleep 次数。"""

    def __init__(self, hits: list, pkg: str | None = QQ, dumpsys: str = '',
                 checks: int = 1):
        self.hits = list(hits)
        self.dev = FakeDevice(pkg, dumpsys)
        self.cfg = types.SimpleNamespace(
            schedule=types.SimpleNamespace(main_page_checks=checks, back_method='系统返回'))
        self.backs = 0
        self.calls = 0

    def snapshot(self):
        return 'SCREEN', 'SOURCE'

    def see(self, key, screen=None, source=None):
        self.calls += 1
        if self.calls - 1 < len(self.hits):
            return self.hits[self.calls - 1]
        return None

    def go_back(self, screen=None, source=None):
        self.backs += 1
        return True


class _SleepPatcher:
    """把 scenario 模块的 time.sleep 换成记录器（time 是共享模块，退出时恢复）。"""

    def __enter__(self):
        self.calls: list[float] = []
        self._orig = scenario_mod.time.sleep
        scenario_mod.time.sleep = self.calls.append
        return self

    def __exit__(self, *exc):
        scenario_mod.time.sleep = self._orig


def _make_runner() -> Runner:
    """不跑 __init__（会连设备/加载 OCR），只装配 run_one/reopen_pet_page 需要的属性。"""
    r = Runner.__new__(Runner)
    r.pet_reopens = 0
    r.last_pet_reopen_at = 0.0
    return r


def case_foreground_outside_qq_no_back() -> None:
    """前台已是桌面：一次返回都不按，直接抛 MainPageLost。"""
    scen = GuardedScenario([None, None, None], pkg='com.android.launcher3')
    with _SleepPatcher() as sleep:
        try:
            scen.ensure_main_page()
        except MainPageLost as e:
            assert '前台不在手机 QQ 内' in str(e), e
        else:
            raise AssertionError('前台不在 QQ 时应抛 MainPageLost')
    assert scen.backs == 0, f'不应按返回，实际 {scen.backs} 次'
    assert sleep.calls == [], f'不应 sleep，实际 {sleep.calls}'


def case_back_limit_three() -> None:
    """全程识别不到 main_sign：最多按 3 次返回，每次之间 sleep 1 秒，然后抛异常。"""
    scen = GuardedScenario([])
    with _SleepPatcher() as sleep:
        try:
            scen.ensure_main_page()
        except MainPageLost as e:
            assert '连续按返回 3 次' in str(e), e
        else:
            raise AssertionError('连续返回达到上限应抛 MainPageLost')
    assert scen.backs == 3, f'应恰好按 3 次返回，实际 {scen.backs} 次'
    assert len(sleep.calls) == 3, f'每次返回后应 sleep，实际 {sleep.calls}'


def case_hit_after_first_back() -> None:
    """按一次返回后识别到主页面：返回 source，不再继续按。"""
    scen = GuardedScenario([None, (100, 200, 0.9)])
    with _SleepPatcher() as sleep:
        source = scen.ensure_main_page()
    assert source == 'SOURCE'
    assert scen.backs == 1, f'应只按 1 次返回，实际 {scen.backs} 次'
    assert len(sleep.calls) == 1, f'应 sleep 1 次，实际 {sleep.calls}'


def case_hit_immediately() -> None:
    """一开始就在主页面：不按返回、不 sleep。"""
    scen = GuardedScenario([(1, 2, 1.0)])
    with _SleepPatcher() as sleep:
        assert scen.ensure_main_page() == 'SOURCE'
    assert scen.backs == 0
    assert sleep.calls == []


def case_foreground_fallback_dumpsys() -> None:
    """u2 的 app_current 失败时回退解析 dumpsys，仍能判定"不在 QQ 内"。"""
    scen = GuardedScenario(
        [None], pkg=None,
        dumpsys='  mCurrentFocus=Window{1a2b3c4d u0 com.tencent.mm/com.tencent.mm.ui.LauncherUI}'
    )
    with _SleepPatcher() as sleep:
        try:
            scen.ensure_main_page()
        except MainPageLost as e:
            assert 'com.tencent.mm' in str(e), e
        else:
            raise AssertionError('dumpsys 显示前台是微信时应抛 MainPageLost')
    assert scen.backs == 0
    assert sleep.calls == []


def case_run_one_soft_recover_first() -> None:
    """run_one：回主页面失败 → 先轻量重开宠物页并重试成功，绝不调用重启恢复。"""
    r = _make_runner()
    calls = {'reopen': 0, 'recover': 0}
    seq = [MainPageLost('前台不在手机 QQ 内（com.android.launcher3/.Launcher）'), True]

    r._capture_failure_image = lambda tag: None

    def run_round(scen):
        value = seq.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value

    r._run_round = run_round

    def reopen():
        calls['reopen'] += 1
        return True

    def recover_to_retry(scen, name, fatal):
        calls['recover'] += 1
        return False

    r.reopen_pet_page = reopen
    r._recover_and_retry = recover_to_retry
    assert r.run_one(object(), '测试任务', fatal=False) is True
    assert calls == {'reopen': 1, 'recover': 0}, calls


def case_run_one_soft_recover_fails_then_restart() -> None:
    """run_one：轻量重开失败 → 交回 _recover_and_retry（重启恢复）并保留 fatal 语义。"""
    r = _make_runner()
    calls = {}
    seq = [MainPageLost('连续按返回 3 次仍未回到主页面')]

    r._capture_failure_image = lambda tag: None

    def run_round(_scen):
        raise seq.pop(0)

    r._run_round = run_round
    r.reopen_pet_page = lambda: False

    def recover_to_retry(scen, name, fatal):
        calls['fatal'] = fatal
        raise ScenarioFailed(f'{name} 恢复失败')

    r._recover_and_retry = recover_to_retry
    try:
        r.run_one(object(), '冒险', fatal=False)
    except ScenarioFailed:
        pass
    else:
        raise AssertionError('重启恢复失败时应抛 ScenarioFailed')
    assert calls == {'fatal': False}, calls


def case_reopen_rate_limited() -> None:
    """轻量恢复限流：1 小时内已重开 PET_REOPEN_LIMIT 次 → 直接返回 False 不再重开。"""
    import time as _time

    r = _make_runner()
    r.pet_reopens = PET_REOPEN_LIMIT
    r.last_pet_reopen_at = _time.monotonic()
    called = {'reenter': 0}
    orig = runner_mod.reenter_pet
    runner_mod.reenter_pet = lambda *a, **k: called.__setitem__('reenter', called['reenter'] + 1)
    try:
        assert r.reopen_pet_page() is False
    finally:
        runner_mod.reenter_pet = orig
    assert called['reenter'] == 0, '被限流时不应真的重开'


CASES = [
    case_foreground_outside_qq_no_back,
    case_back_limit_three,
    case_hit_after_first_back,
    case_hit_immediately,
    case_foreground_fallback_dumpsys,
    case_run_one_soft_recover_first,
    case_run_one_soft_recover_fails_then_restart,
    case_reopen_rate_limited,
]


def main() -> int:
    # run_one 里的日志走 modulescope 的 log，测试时静音避免刷屏（不写 runs/）
    runner_mod.log = lambda *a, **k: None
    scenario_mod.log = lambda *a, **k: None
    failed = 0
    for case in CASES:
        try:
            case()
        except AssertionError as e:
            failed += 1
            print(f'✗ {case.__name__}: {e}')
        else:
            print(f'✓ {case.__name__}')
    print(f'\n{len(CASES) - failed}/{len(CASES)} 通过')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
