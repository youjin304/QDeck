"""Configuration defaults, migration, saving, and fan curve calculations."""
from __future__ import annotations

import json
import math
import os
import re
import threading

from qdeck_data import Log, app_data_dir, config_path, resource_dir, script_dir
from qdeck_windows import KEY_BLOCK_ITEMS, QT_HOTKEY_ACTIONS, parse_hotkey


CONFIG_VERSION = 6
MIN_WRITE_GAP_S = 4.0


# 2. 配置存储：JSON + 防抖原子写（“记忆功能”的根基）
DEFAULT_CONFIG: dict = {
    "version": CONFIG_VERSION,
    "window": {"geometry": "", "zoomed": False},
    "mem": {"trim_on_start": False, "light_gpu": False, "keep_sampler_pages": False},
    #: 温度显示单位：C = 摄氏度（默认），F = 华氏度。
    #: 内部计算与存储永远是摄氏度，只有显示和输入时才换算。
    "temp_unit": "C",
    #: 字体目录。空串 = 用默认的 <数据目录>\fonts。
    #: 单独放一个目录是想让字体能攒着复用：换机器、重装程序，
    #: 把字体目录指回老地方就行，不用重新导入一遍。
    "font_dir": "",
    "ui": {"font_family": "", "font_scale": 1.0, "chart_minutes": 10, "animations": True},
    #: 按键屏蔽：打游戏时把 Win 键这类容易误触的键按死。
    #: 每一项对应 KEY_BLOCK_ITEMS 里的一个 key。
    "keys": {
        "win": False, "alt_tab": False, "alt_f4": False,
        "ctrl_esc": False, "alt_esc": False,
        #: 启动程序时自动恢复上次的屏蔽状态
        "block_on_start": False,
    },
    #: 全局快捷键。空串 = 不绑定。格式形如 "Ctrl+Alt+W"。
    "hotkeys": {
        "enabled": True,
        "toggle_keyblock": "",
        "toggle_window": "",
        "minimize_tray": "",
        "apply_now": "",
    },
    "control": {
        "poll_ms": 5000,
        "hysteresis_pct": 3,
        #: 写入最小间隔（秒）。EC 是慢速单片机，写太密会来不及响应。
        "ec_write_min_gap_s": MIN_WRITE_GAP_S,
        #: EC 故障保护（熔断）：多久窗口内出现几次事件 13 才交回自动控制。
        #: 默认阈值 4 —— 1~2 次/小时是这套架构的底噪，不该打断控制。
        "ec_fuse_enabled": True,
        "ec_fuse_count": 4,
        "ec_fuse_window_min": 10,
        #: 只读监控（不接管风扇）。★默认开启★ —— 程序开起来只显示温度和
        #: 曲线落点，一个字节都不写 EC。想让它真的控风扇，必须由用户主动
        #: 切到「跟随曲线」。这样就绝不会出现“一打开就把我的风扇接管了”。
        "dry_run": True,
        "write_enabled": True,
        #: 只读监控下要不要仍然去读 EC 的风扇寄存器。
        #: ★ 默认关 ★ —— 每读一次都要起一个 ec-probe 进程，而只读监控
        #: 没接管风扇、EC 跑的是它自己的曲线，读到的基本是 0xFF（"自动"，
        #: 没有数字），历史图上那条风扇线根本画不出来。纯浪费 CPU。
        #: 想盯着原机调度的可以打开。
        "read_ec_in_readonly": False,
        #: 兼容旧配置字段（真正决定接管与否的是 dry_run）
        "auto_apply": True,
        "temp_warn": 85,
        "temp_hot": 95,
        # 说明：曾经有过 cpu_danger / cpu_hysteresis / gpu_danger /
        # gpu_hysteresis 这组"危险阈值+滞回"配置。它已经从控制回路里
        # 彻底移除 —— 风扇转速只由曲线决定，不再叠第二层逻辑。
        # 旧配置里残留的这几个键会被忽略（sanitize 时丢弃）。
    },
    "current_mode": "办公模式",
    "mode_curves": {
        # 办公：优先安静，但**不牺牲供电管** —— 所以 38°C 就开始起转，
        # 只是坡度平缓，到 85°C 也才 92%。
        "办公模式": {
            "cpu": [[40, 22], [50, 28], [60, 38], [70, 52], [75, 65],
                    [80, 80], [85, 92], [95, 100]],
            "gpu": [[38, 25], [48, 35], [55, 48], [60, 60], [65, 72],
                    [70, 85], [75, 95], [85, 100]],
        },
        # 游戏：持续 165~170W 那一档，**保护 86941 是第一目标**。
        # GPU 35°C 就 30%，58°C 到 70%，73°C 满 —— 比 CPU 明显提前。
        "游戏模式": {
            "cpu": [[40, 28], [50, 38], [60, 50], [68, 62], [74, 74],
                    [80, 87], [85, 96], [95, 100]],
            "gpu": [[35, 30], [45, 45], [52, 58], [58, 70], [63, 82],
                    [68, 92], [73, 100]],
        },
        # 狂暴：散热拉满。GPU 32°C 起转、68°C 就满速 —— 把供电管按死。
        "狂暴模式": {
            "cpu": [[35, 35], [45, 48], [55, 62], [63, 76], [70, 88],
                    [78, 97], [85, 100]],
            "gpu": [[32, 40], [42, 55], [50, 70], [57, 82], [63, 92],
                    [68, 100]],
        },
        # 自定义：给个中庸起点，用户自己改
        "自定义模式": {
            "cpu": [[40, 26], [50, 36], [60, 48], [70, 62], [76, 74],
                    [82, 88], [88, 96], [95, 100]],
            "gpu": [[36, 28], [46, 42], [54, 55], [60, 68], [65, 80],
                    [70, 92], [75, 100]],
        },
    },
    "profiles": [],
    "profile_index": 0,
    # ----------------------------------------------------------------
    # 性能模式跟随（来自控制台，详见 PERF_MODES 的注释）
    #   enabled  : 是否监听性能模式变化
    #   auto_fan : 模式一变就跟着切本程序的风扇模式
    #   map      : ControlCenter 键 -> 本程序的风扇模式（不写就用内置默认）
    # 只读不写 —— 本程序**不会**去改 EC 的功耗表，只跟着切自己的风扇曲线。
    # 注意：这里不写死 map，默认映射由 perf_fan_mode() 从 PERF_MODES 兜底，
    # 免得同一份对应关系在两处各写一遍。
    # ----------------------------------------------------------------
    "perf_mode": {
        "enabled": True,
        "auto_fan": False,
        # ★ 实验性：切模式时要不要连 EC 那条路一起切（发 SMI 768）★
        # 默认关闭。关着就只切 Windows 电源方案（息屏/睡眠/亮度那些），
        # 打开才会真的动 EC 的功耗表 —— 那才是"真的切了模式"。
        # 之所以默认关：控制台是别的机型 的，模式号语义来自它的代码。
        "ec_switch": False,
        # ★ 拔电跳办公、插电回原模式 ★
        # 照抄原控制台的行为（它注册表里那个 ModeBeforeDC 就是干这个的）。
        # 默认开 —— 拔电还留在狂暴，电池放电会非常快，而且功率撑不住，现已改动。
        "auto_ac": True,
    },
    # ----------------------------------------------------------------
    # 机型能力（三风扇 / RGB 灯 / 固件模式协议）—— **探测一次就存下来**
    #
    # 探测要连发 6 次 SMI（每次十几毫秒）再读反馈，而且结果**永远不会变**
    # （硬件是死的）。每次开软件都重测一遍纯属浪费，用户也嫌烦。
    # 想重测就点设置页那个「重新检测」。
    #
    # 存 {"fan3": bool, "led": bool}
    # ----------------------------------------------------------------
    "caps": {},
}

MODE_ORDER = ["办公模式", "游戏模式", "狂暴模式", "自定义模式"]
MODE_DEFAULTS = {k: v for k, v in DEFAULT_CONFIG["mode_curves"].items()}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def clean_curve(raw, fallback):
    """把外部数据（配置/老 .dat）整理成合法曲线：[[temp, pct], ...]。"""
    pts = []
    try:
        for item in raw or []:
            x, y = float(item[0]), float(item[1])
            x = max(20.0, min(110.0, x))
            y = max(0.0, min(100.0, y))
            pts.append([round(x, 2), round(y, 2)])
    except Exception:
        pts = []
    if len(pts) < 2:
        return [list(p) for p in (fallback or MODE_DEFAULTS["自定义模式"]["cpu"])]
    pts.sort(key=lambda p: p[0])
    # 合并极近的点，避免出现零宽区间
    merged = [pts[0]]
    for p in pts[1:]:
        if p[0] - merged[-1][0] < 0.5:
            merged[-1] = p
        else:
            merged.append(p)
    return merged if len(merged) >= 2 else [list(p) for p in fallback]


class ConfigStore:
    """线程安全 + 防抖 + 原子替换的配置存储。"""

    def __init__(self, path: str | None = None, *, default_poll_ms: int | None = None,
                 reset_legacy_follow: bool = False):
        self.path = path or config_path()
        self.reset_legacy_follow = reset_legacy_follow
        self.lock = threading.RLock()
        self._save_lock = threading.RLock()
        self.data = json.loads(json.dumps(DEFAULT_CONFIG))
        if default_poll_ms is not None:
            self.data["control"]["poll_ms"] = default_poll_ms
        self._timer: threading.Timer | None = None
        self._dirty = False
        self.load()

    # ---------- 读写 ----------
    def load(self) -> None:
        # 除了数据目录里的配置，还认"程序旁边放一份"的绿色版用法
        baseline = self.data
        for cand in (self.path, os.path.join(script_dir(), "config.json"),
                     os.path.join(app_data_dir(), "config.json")):
            try:
                if not os.path.isfile(cand):
                    continue
                with open(cand, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    with self.lock:
                        old_ver = int(raw.get("version", 1) or 1)
                        self.data = _deep_merge(json.loads(json.dumps(baseline)), raw)
                    self._migrate(old_ver)
                    self._sanitize()
                    Log.write(f"[config] loaded {cand} (v{old_ver}->v{CONFIG_VERSION})")
                    return
            except Exception:
                self.data = baseline
                Log.exception(f"load config {cand}")
        Log.write("[config] using defaults")

    def _migrate(self, old_ver: int) -> None:
        """版本迁移。

        v2 -> v3：CPU/GPU 默认曲线重做（危险区分开：CPU 75~85、GPU 65~75）。
        只覆盖三个“预设”模式的曲线 —— 用户自己攒的“自定义模式”和方案不动，
        否则会把人家的调参成果冲掉。

        v3 -> v4：把「只读监控」变成默认。老配置里 dry_run=False，
        程序一启动就接管风扇 —— 用户反馈“一打开风扇就被接管了”。
        升级时强制切成只读，让用户自己决定要不要接管。

        v4 -> v5：界面多了「自定义颜色」（ui.colors，24 个令牌）。
        老配置里没有这个键 —— 补一个空的即可，界面会用出厂配色；
        如果**已经有**（用户手改过配置），就在这里做一次规整：
        只留合法的 #rgb/#rrggbb/#rrggbbaa，其余一律丢掉。
        配置是能手改的 JSON，一个手滑的值会让整个界面变成一个颜色，
        所以宁可在这里丢，也别让它带到渲染层。
        （这一步**不改任何已有取值** —— 只有新增的键需要补，
         用户的曲线、方案、开关一律不动。）
        """
        if old_ver >= CONFIG_VERSION:
            return
        if old_ver < 3:
            for mode in ("办公模式", "游戏模式", "狂暴模式"):
                mc = self.data.setdefault("mode_curves", {}).setdefault(mode, {})
                mc["cpu"] = [list(p) for p in MODE_DEFAULTS[mode]["cpu"]]
                mc["gpu"] = [list(p) for p in MODE_DEFAULTS[mode]["gpu"]]
            Log.write("[config] 已更新三个预设模式为新的 CPU/GPU 分离曲线")
        if old_ver < 4:
            self.data.setdefault("control", {})["dry_run"] = True
            Log.write("[config] 已切换为默认只读监控（不接管风扇）")
        if old_ver < 5:
            ui = self.data.setdefault("ui", {})
            raw = ui.get("colors")
            clean = {}
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", v):
                        clean[str(k)] = v
            ui["colors"] = clean
            dropped = (len(raw) - len(clean)) if isinstance(raw, dict) else 0
            Log.write(f"[config] 自定义颜色：保留 {len(clean)} 项"
                      + (f"，丢弃 {dropped} 项非法值" if dropped else ""))
        if old_ver < 6 and self.reset_legacy_follow:
            # S8 旧版的跟随授权仅适用于当次运行。
            self.data["control"]["dry_run"] = True
        self.data["version"] = CONFIG_VERSION

    def _sanitize(self) -> None:
        d = self.data
        d["version"] = CONFIG_VERSION
        for mode in MODE_ORDER:
            mc = d.setdefault("mode_curves", {}).setdefault(mode, {})
            mc["cpu"] = clean_curve(mc.get("cpu"), MODE_DEFAULTS[mode]["cpu"])
            mc["gpu"] = clean_curve(mc.get("gpu"), MODE_DEFAULTS[mode]["gpu"])
        if d.get("current_mode") not in MODE_ORDER:
            d["current_mode"] = "办公模式"
        profiles = []
        for p in d.get("profiles", []) or []:
            if not isinstance(p, dict):
                continue
            profiles.append({
                "name": str(p.get("name") or "方案")[:24],
                "cpu": clean_curve(p.get("cpu"), MODE_DEFAULTS["自定义模式"]["cpu"]),
                "gpu": clean_curve(p.get("gpu"), MODE_DEFAULTS["自定义模式"]["gpu"]),
            })
        d["profiles"] = profiles
        try:
            d["profile_index"] = max(0, min(len(profiles) - 1, int(d.get("profile_index", 0))))
        except Exception:
            d["profile_index"] = 0
        c = d.setdefault("control", {})
        c["poll_ms"] = max(500, min(10000, int(c.get("poll_ms", 2000))))
        c["hysteresis_pct"] = max(0, min(20, int(c.get("hysteresis_pct", 1))))
        c["read_ec_in_readonly"] = bool(c.get("read_ec_in_readonly", False))
        # 清理已废弃的"危险阈值/滞回"配置项（功能已移除，留着只会误导）
        for stale in ("cpu_danger", "cpu_hysteresis", "gpu_danger",
                      "gpu_hysteresis", "hysteresis_floor"):
            c.pop(stale, None)
        d.setdefault("ui", {})["font_scale"] = max(0.6, min(2.0, float(d["ui"].get("font_scale", 1.0) or 1.0)))
        d["ui"]["chart_minutes"] = max(2, min(60, int(d["ui"].get("chart_minutes", 10) or 10)))
        # 字体目录：只收字符串，路径有效性在 configured_fonts_dir() 里判断
        d["font_dir"] = str(d.get("font_dir", "") or "").strip()
        memory = d.get("mem")
        if not isinstance(memory, dict):
            memory = d["mem"] = {}
        for key in DEFAULT_CONFIG["mem"]:
            memory[key] = memory.get(key) is True
        # 按键屏蔽：只留已知的项，值统一成 bool
        k = d.setdefault("keys", {})
        if not isinstance(k, dict):
            k = {}
            d["keys"] = k
        for _key, _label, _tip in KEY_BLOCK_ITEMS:
            k[_key] = bool(k.get(_key, False))
        k["block_on_start"] = bool(k.get("block_on_start", False))
        # 全局快捷键：值必须是能解析的字符串，解析不了就当没绑
        hk = d.setdefault("hotkeys", {})
        if not isinstance(hk, dict):
            hk = {}
            d["hotkeys"] = hk
        hk["enabled"] = bool(hk.get("enabled", True))
        for _action, _label, _hint in QT_HOTKEY_ACTIONS:
            if _action in hk:
                text = str(hk[_action] or "").strip()
                hk[_action] = text if parse_hotkey(text)[1] else ""
        # 曾经有个"界面提示文字(custom_text)"功能，已经撤掉了，
        # 旧配置里残留的键顺手丢掉，别让它一直躺在 json 里。
        d["ui"].pop("custom_text", None)

    def save(self, force: bool = False) -> None:
        with self._save_lock:
            try:
                with self.lock:
                    payload = json.dumps(self.data, ensure_ascii=False, indent=2)
                    self._dirty = False
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self.path)
            except Exception:
                with self.lock:
                    self._dirty = True
                Log.exception("save config")

    def schedule_save(self, delay: float = 0.6) -> None:
        """防抖保存：连续拖动曲线时不会每帧都写盘。"""
        with self.lock:
            self._dirty = True
            if self._timer is not None:
                self._timer.cancel()
            t = threading.Timer(delay, self.flush, kwargs={"from_timer": True})
            t.daemon = True
            self._timer = t
            t.start()

    def flush(self, *, from_timer: bool = False) -> None:
        with self._save_lock:
            with self.lock:
                if from_timer and self._timer is not threading.current_thread():
                    return
                if self._timer is not None:
                    self._timer.cancel()
                    self._timer = None
                dirty = self._dirty
            if dirty:
                self.save()

    # ---------- 便捷访问 ----------
    def get(self, *keys, default=None):
        node = self.data
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node

    def set(self, value, *keys, save: bool = True) -> None:
        with self.lock:
            node = self.data
            for k in keys[:-1]:
                node = node.setdefault(k, {})
            node[keys[-1]] = value
            if save:
                self.schedule_save()

    def mode_curve(self, mode: str, which: str):
        return self.data["mode_curves"].get(mode, {}).get(which, [])

    def fan_curve_snapshot(self):
        """Read both channels under the same lock, then release it before sampling."""
        with self.lock:
            mode = self.get("current_mode", default="办公模式")
            return curve_snapshot(self.mode_curve(mode, "cpu"), self.mode_curve(mode, "gpu"))


# 3. 曲线插值（线性插值 + 越界夹紧）
def curve_speed(points, temp: float) -> float:
    """按曲线把温度换算成风扇转速百分比（0~100）。"""
    if not points:
        return 0.0
    pts = points
    if temp <= pts[0][0]:
        return float(pts[0][1])
    if temp >= pts[-1][0]:
        return float(pts[-1][1])
    for i in range(1, len(pts)):
        t0, s0 = pts[i - 1]
        t1, s1 = pts[i]
        if temp <= t1:
            span = (t1 - t0) or 1.0
            return float(s0 + (s1 - s0) * (temp - t0) / span)
    return float(pts[-1][1])


def effective_write_gap(seconds):
    """Older configs can store a shorter interval than the controller allows."""
    try:
        gap = float(seconds)
    except (TypeError, ValueError, OverflowError):
        return MIN_WRITE_GAP_S
    return max(MIN_WRITE_GAP_S, gap)


def curve_snapshot(cpu_curve, gpu_curve):
    """Freeze mutable editor lists. An unusable pair cannot authorize either fan."""
    try:
        curves = tuple(tuple((float(x), float(y)) for x, y in points) for points in (cpu_curve, gpu_curve))
        for points in curves:
            if not 1 <= len(points) <= 256:
                return (), ()
            previous = 20
            for x, y in points:
                if not (previous <= x <= 110 and 0 <= y <= 100):
                    return (), ()
                previous = x
        return curves
    except (TypeError, ValueError, OverflowError):
        return (), ()


def fan_targets(curves, cpu, gpu, computed=None):
    """Reuse native results only for the exact curve and temperature pair."""
    cpu_curve, gpu_curve = curves
    if not cpu_curve or not gpu_curve or cpu is None or gpu is None:
        return None
    if not math.isfinite(cpu) or not math.isfinite(gpu):
        return None
    if computed is not None and computed.curves == curves and computed.temperatures == (cpu, gpu):
        targets = computed.targets
    else:
        # The mode may have changed during sampling, or a backup sensor supplied
        # one of the readings only after the native frame was decoded.
        targets = curve_speed(cpu_curve, cpu), curve_speed(gpu_curve, gpu)
    return targets if all(0 <= value <= 100 for value in targets) else None


def curve_eval(points, count: int = 60):
    """给绘图用：把折线细分成 count 段，返回 [(temp, pct), ...]。"""
    if not points:
        return []
    lo, hi = 20.0, 110.0
    out = []
    for i in range(count + 1):
        t = lo + (hi - lo) * i / count
        out.append((t, curve_speed(points, t)))
    return out


MODE_BADGE = {
    "办公模式": "静音", "游戏模式": "均衡",
    "狂暴模式": "全速", "自定义模式": "自定",
}


def migrate_legacy_curves(cfg: ConfigStore) -> int:
    """把旧版 .dat 曲线导入成方案；只在方案为空时做一次。"""
    if cfg.data.get("profiles"):
        return 0
    import pickle
    search_dirs = [script_dir(), resource_dir(), os.getcwd(), app_data_dir()]
    found = 0
    for i in (1, 2, 3):
        fname = f"fan_curve{i}.dat"
        for d in search_dirs:
            path = os.path.join(d, fname)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as f:
                    data = pickle.load(f)
                if isinstance(data, (tuple, list)) and len(data) == 2:
                    cpu = clean_curve(data[0], MODE_DEFAULTS["自定义模式"]["cpu"])
                    gpu = clean_curve(data[1], MODE_DEFAULTS["自定义模式"]["gpu"])
                    cfg.data["profiles"].append({"name": f"旧方案{i}", "cpu": cpu, "gpu": gpu})
                    found += 1
                    Log.write(f"[migrate] imported {path}")
            except Exception:
                Log.exception(f"migrate {path}")
            break
    if found:
        cfg.data["profile_index"] = 0
        cfg.save()
    return found
