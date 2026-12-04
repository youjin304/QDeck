"""Application data paths, migration, and logging."""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from qdeck_config import ConfigStore


APP_NAME = "QDeck"

APP_ID = "QDeck"

DATA_DIR_NAME = APP_NAME
#: 用过的旧根目录名，启动时自动把里面的东西搬进新结构
LEGACY_DATA_DIR_NAMES = (
    "THUNDEROBOT FanControl", "THUNDEROBOT Fancontrol",
    "笔记本风扇控制", "风扇控制", "LaptopFanControl",
)
#: 数据根目录下的功能子目录
SUB_CONFIG = "config"
SUB_LOGS = "logs"
SUB_FONTS = "fonts"
SUB_ICONS = "icons"
SUB_BACKUP = "backup"


def script_dir() -> str:
    """返回“程序所在目录”（兼容 PyInstaller onefile / onedir / 直接跑源码）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir() -> str:
    """返回只读资源目录（onefile 解包目录优先）。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return meipass
    return script_dir()


def data_dir() -> str:
    """data 子目录；没有就退化为程序目录本身。"""
    for base in (resource_dir(), script_dir()):
        d = os.path.join(base, "data")
        if os.path.isdir(d):
            return d
    return script_dir()


def default_data_dir() -> str:
    """默认数据根目录：%APPDATA%\\LaptopFanControl（软件名，不带机器品牌）。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, DATA_DIR_NAME)


def data_sub(name: str, create: bool = True) -> str:
    """数据根目录下的功能子目录（config / logs / fonts / icons）。

    「软件名 + 功能」里的那一半"功能"就在这儿：根目录是软件名，
    下面每个子目录各管一件事，找起来不用猜。
    """
    d = os.path.join(app_data_dir(), name)
    if create:
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
    return d


def config_dir() -> str:
    """配置目录。"""
    return data_sub(SUB_CONFIG)


def logs_dir() -> str:
    """日志目录（运行日志 / 自检报告 / 启动追踪）。"""
    return data_sub(SUB_LOGS)


def icons_dir() -> str:
    """图标目录（自定义图标 + 自带图标的稳定副本）。"""
    return data_sub(SUB_ICONS)


def default_fonts_dir() -> str:
    """默认字体目录，可用配置项 font_dir 改到别处。"""
    return data_sub(SUB_FONTS)


def active_fonts_dir(configured="", *, create=True) -> str:
    if configured and os.path.isdir(configured):
        return os.path.abspath(configured)
    return data_sub(SUB_FONTS, create=create)


def config_path() -> str:
    """配置文件的完整路径。"""
    return os.path.join(config_dir(), "config.json")


def custom_icon_path() -> str:
    """用户自定义图标的完整路径。"""
    return os.path.join(icons_dir(), "custom_icon.ico")


def log_path() -> str:
    """运行日志的完整路径。"""
    return os.path.join(logs_dir(), "fancontrol.log")


def _data_dir_pointer() -> str:
    """指向"自定义数据目录"的小文件（永远放在默认目录里）。

    为什么需要它：用户可以把配置/日志放到别的盘，但程序得先知道去哪找。
    所以指针本身必须放在一个固定位置 —— 就用 %APPDATA%。
    """
    return os.path.join(default_data_dir(), "data_location.txt")


def _pointer_candidates() -> list:
    """指针可能待过的地方：新位置优先，再兜历史位置。

    正常情况迁移已经把指针挪到新位置了；这里再兜一层，是为了防止
    迁移因为权限之类的原因没跑成，结果把用户自定义的数据目录弄丢。
    """
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    out = [_data_dir_pointer()]
    for name in LEGACY_DATA_DIR_NAMES:
        p = os.path.join(base, name, "data_location.txt")
        if p not in out:
            out.append(p)
    return out


def get_custom_data_dir() -> str:
    """读取用户自定义的数据目录；没设置或无效时返回空串。"""
    for p in _pointer_candidates():
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    d = f.read().strip()
                if d and os.path.isdir(d):
                    return d
        except OSError:
            continue
    return ""


def set_custom_data_dir(path: str) -> bool:
    """设置自定义数据目录。传空串表示恢复默认。返回是否写入成功。"""
    try:
        ptr = _data_dir_pointer()
        os.makedirs(os.path.dirname(ptr), exist_ok=True)
        if not path:
            if os.path.isfile(ptr):
                os.remove(ptr)
            return True
        path = os.path.abspath(path)
        os.makedirs(path, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                         dir=os.path.dirname(ptr)) as f:
            staged = Path(f.name)
            try:
                f.write(path)
                f.close()
                staged.replace(ptr)
            finally:
                staged.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def app_data_dir() -> str:
    """实际使用的数据根目录（软件名那层）。

    优先用用户自定义的位置；没有就用 %APPDATA%\\LaptopFanControl。
    程序放在哪个盘都无所谓 —— 这里从来不依赖 C 盘。
    配置/日志/字体/图标分别在它下面的 config / logs / fonts / icons。
    """
    custom = get_custom_data_dir()
    d = custom or default_data_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        try:
            d = tempfile.gettempdir()
        except Exception:
            d = "."
    return d


def relocate_app_data(destination: Path, cfg: ConfigStore) -> None:
    source = Path(app_data_dir()).resolve()
    destination = destination.resolve()
    if source == destination:
        return
    folders = (SUB_CONFIG, SUB_LOGS, SUB_ICONS, SUB_FONTS, SUB_BACKUP)
    if any(destination.is_relative_to(source / name) or source.is_relative_to(destination / name)
           for name in folders):
        raise OSError("请选择配置、日志、字体、图标和备份子目录以外的位置。")

    def check_entries(directory, names):
        for name in names:
            item = Path(directory, name)
            attributes = item.lstat().st_file_attributes
            if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(f"搬家数据中包含链接或联接点：{item}")
        return ()

    destination.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".qdeck-move-", dir=destination))
    incoming = stage / "incoming"
    previous = stage / "previous"
    installed = []
    replaced = []
    try:
        previous.mkdir()
        for name in folders:
            for root in (destination, source):
                folder = root / name
                if not os.path.lexists(folder):
                    continue
                check_entries(root, (name,))
                shutil.copytree(folder, incoming / name, dirs_exist_ok=True, ignore=check_entries)
        with cfg.lock:
            payload = json.dumps(cfg.data, ensure_ascii=False, indent=2)
        config = incoming / SUB_CONFIG / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(payload, encoding="utf-8")
        for folder in incoming.iterdir():
            target = destination / folder.name
            if os.path.lexists(target):
                target.replace(previous / folder.name)
                replaced.append(folder.name)
            folder.replace(target)
            installed.append(folder.name)
        if not set_custom_data_dir(str(destination)):
            raise OSError("无法保存新的数据目录。")
    except Exception:
        try:
            for name in reversed(installed):
                (destination / name).replace(incoming / name)
            for name in reversed(replaced):
                (previous / name).replace(destination / name)
        except OSError as error:
            raise OSError(f"恢复目标目录时遇到错误，搬家副本保存在 {stage}") from error
        shutil.rmtree(stage, ignore_errors=True)
        raise
    shutil.rmtree(stage, ignore_errors=True)


def find_asset(*names: str) -> str | None:
    """在若干候选目录里按名字找文件（Windows 不区分大小写，这里显式再兜一层）。"""
    dirs = [data_dir(), resource_dir(), script_dir(), app_data_dir()]
    for name in names:
        for d in dirs:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        low = name.lower()
        for d in dirs:
            try:
                for entry in os.listdir(d):
                    if entry.lower() == low:
                        p = os.path.join(d, entry)
                        if os.path.isfile(p):
                            return p
            except OSError:
                continue
    return None


# ---------------------------------------------------------------------
# 数据布局迁移：旧的"平铺 + 品牌名" → 新的"软件名根目录 + 功能子目录"
# ---------------------------------------------------------------------
#: 旧布局里平铺在根目录的文件，分别该归到哪个功能子目录
_FLAT_TO_SUB = {
    "config.json": SUB_CONFIG,
    "fancontrol.log": SUB_LOGS,
    "fancontrol.log.1": SUB_LOGS,
    "selftest.log": SUB_LOGS,
    "startup_trace.log": SUB_LOGS,
    "writetest.log": SUB_LOGS,
    "custom_icon.ico": SUB_ICONS,
    "icon.ico": SUB_ICONS,
}


def _belongs_in_backup(name: str) -> bool:
    """判断一个散落在数据根目录的文件是不是"历史留档"，该收进 backup\\。

    只认很明确的特征，宁可漏收也不误伤：
      * *.bak / *.bak-xxx  —— 备份文件
      * vbs*.json          —— 早期"开机自启 VBS"实验留下的配置
      * *.old / *.tmp
    """
    low = name.lower()
    if ".bak" in low or low.endswith((".old", ".tmp")):
        return True
    if low.startswith("vbs") and low.endswith(".json"):
        return True
    return False
#: 迁移过程中发生的事，等 Log 可用后再落盘（迁移跑在 Log 之前）
_MIGRATION_NOTES: list = []


def _move_if_absent(src: str, dst: str) -> bool:
    """目标不存在才搬（不覆盖任何已有数据），成功返回 True。"""
    try:
        if not os.path.isfile(src):
            return False
        if os.path.exists(dst):
            return False
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        return True
    except Exception:
        return False


def _restructure_flat(root: str) -> None:
    """把 root 下平铺的旧文件收进功能子目录。"""
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        src = os.path.join(root, name)
        if not os.path.isfile(src):
            continue
        sub = _FLAT_TO_SUB.get(name.lower())
        if not sub and _belongs_in_backup(name):
            sub = SUB_BACKUP
        if not sub:
            continue
        if _move_if_absent(src, os.path.join(root, sub, name)):
            _MIGRATION_NOTES.append(f"{root}\\{name} -> {sub}\\")
    # fonts 目录本来就叫 fonts，位置没变，不用动


def _prune_empty_dirs(root: str) -> None:
    """删掉 root 下面（含 root 自己）的空目录，只删空的。

    os.rmdir 对非空目录必然失败 —— 正好当安全闸：里面有东西就一定留着。
    """
    for _ in range(3):                      # 嵌套的空目录可能要扫几轮
        try:
            subs = [n for n in os.listdir(root)
                    if os.path.isdir(os.path.join(root, n))]
        except OSError:
            return
        if not subs:
            break
        for n in subs:
            try:
                os.rmdir(os.path.join(root, n))
            except OSError:
                pass


def migrate_data_layout() -> None:
    """把历史数据搬进「软件名根目录 + 功能子目录」，只在需要时动手。

    要认三种历史布局：
      A. 根目录叫 THUNDEROBOT FanControl，文件平铺     （改名之前）
      B. 根目录叫 LaptopFanControl，文件还是平铺的     （过渡期）
      C. 用户自定义过数据目录，里面也是平铺的         （跟着一起整理）

    原则：只搬不动刀 —— 目标已存在就原地不动，绝不覆盖；
    旧根目录只有彻底空了才删，留一个空壳子也不影响使用。
    """
    if os.name != "nt":
        return
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    new_root = default_data_dir()

    # 1) 指针文件：自定义数据目录的小纸条，从旧根目录挪到新根目录
    new_ptr = os.path.join(new_root, "data_location.txt")
    if not os.path.isfile(new_ptr):
        for name in LEGACY_DATA_DIR_NAMES:
            old_ptr = os.path.join(base, name, "data_location.txt")
            if os.path.isfile(old_ptr) and _move_if_absent(old_ptr, new_ptr):
                _MIGRATION_NOTES.append("data_location.txt -> 新根目录")
                break

    # 2) 活动数据目录（可能是自定义的），先把平铺文件收好
    active = app_data_dir()
    _restructure_flat(active)

    # 3) 旧根目录 → 新根目录（只在活动的就是新的默认根、且新根还没有配置时）
    if os.path.normcase(active) == os.path.normcase(new_root):
        has_cfg = os.path.isfile(config_path())
        for name in LEGACY_DATA_DIR_NAMES:
            old_root = os.path.join(base, name)
            if not os.path.isdir(old_root):
                continue
            if os.path.normcase(old_root) == os.path.normcase(new_root):
                continue
            if not has_cfg:
                try:
                    for entry in os.listdir(old_root):
                        src = os.path.join(old_root, entry)
                        if os.path.isfile(src):
                            sub = _FLAT_TO_SUB.get(entry.lower())
                            dst = (os.path.join(new_root, sub, entry) if sub
                                   else os.path.join(new_root, entry))
                            if _move_if_absent(src, dst):
                                _MIGRATION_NOTES.append(f"{name}\\{entry} -> 新结构")
                        elif os.path.isdir(src) and entry.lower() == SUB_FONTS:
                            # 字体整目录并过去（逐个文件，避免覆盖同名）
                            os.makedirs(os.path.join(new_root, SUB_FONTS), exist_ok=True)
                            for fn in os.listdir(src):
                                _move_if_absent(
                                    os.path.join(src, fn),
                                    os.path.join(new_root, SUB_FONTS, fn))
                            _MIGRATION_NOTES.append(f"{name}\\fonts -> 新结构")
                except OSError:
                    pass
                has_cfg = os.path.isfile(config_path())
            # 清空的旧根目录直接删掉，别留着那个品牌名
            _prune_empty_dirs(old_root)
            try:
                leftovers = os.listdir(old_root)
                if not leftovers:
                    os.rmdir(old_root)
                    _MIGRATION_NOTES.append(f"已删除空的旧目录 {name}\\")
            except OSError:
                pass


# 路径必须在任何东西读配置/写日志之前定下来，所以这里就跑一次。
# 整个函数里每个文件操作都单独兜了异常，最坏情况也只是不迁移。
try:
    migrate_data_layout()
except Exception:
    pass


class Log:
    _lock = threading.Lock()
    #: 日志路径延迟确定：模块导入时数据目录可能刚被迁移过，
    #: 这里每次写入前都取一次，比在导入期算好更稳。
    _max_bytes = 256 * 1024
    #: 写失败只报一次，别刷屏
    _warned = False

    @classmethod
    def _file(cls) -> str:
        return log_path()

    @classmethod
    def clear_files(cls) -> tuple[int, int]:
        folder = Path(logs_dir())
        if folder.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("日志文件夹是链接，无法从这里清理。")
        removed = failed = 0
        with cls._lock:
            for name, subfolder in _FLAT_TO_SUB.items():
                if subfolder != SUB_LOGS:
                    continue
                try:
                    (folder / name).unlink()
                    removed += 1
                except FileNotFoundError:
                    continue
                except OSError:
                    failed += 1
        return removed, failed

    @classmethod
    def write(cls, msg: str) -> None:
        line = f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n"
        path = cls._file()
        try:
            with cls._lock:
                if os.path.exists(path) and os.path.getsize(path) > cls._max_bytes:
                    try:
                        os.replace(path, path + ".1")
                    except OSError:
                        pass
                with open(path, "a", encoding="utf-8") as f:
                    f.write(line)
            return
        except OSError as exc:
            if cls._warned:
                return
            cls._warned = True
            note = (f"[log] ★ 写日志失败：{path}（{exc}）\n"
                    f"[log]    之后不再重复提示。日志会尝试写到临时目录。\n")
            try:
                sys.stderr.write(note)
            except Exception:
                pass
            try:
                tmp = os.path.join(os.environ.get("TEMP")
                                   or os.environ.get("TMP") or ".", 
                                   "fancontrol_fallback.log")
                with open(tmp, "a", encoding="utf-8") as f:
                    f.write(note)
                    f.write(line)
            except Exception:
                pass

    @classmethod
    def exception(cls, where: str) -> None:
        import traceback
        cls.write(f"[ERROR] {where}\n{traceback.format_exc()}")
