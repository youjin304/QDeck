# QDeck

**广达第三方控制台 · Windows x64**

监控 CPU、GPU、风扇和显存，查看历史曲线并导出 CSV。支持按机型使用自定义风扇曲线、切换性能档位、管理触摸板和内置摄像头。

## 下载

**当前版本 5.35.7** · [安装版](https://github.com/youjin304/QDeck/releases/download/v5.35.7/QDeckSetup.exe) · [便携版](https://github.com/youjin304/QDeck/releases/download/v5.35.7/QDeck-5.35.7-portable.zip) · [更新记录](https://github.com/youjin304/QDeck/releases)

安装版直接运行 `QDeckSetup.exe`。便携版完整解压后运行 `QDeck.exe`。两个包均包含运行依赖和 `ec-probe`，可直接使用随包组件。

从 5.35.4 起，安装版可在「设置 → 关于 QDeck」检查 GitHub 更新并点击「立即更新」。QDeck 会下载、校验、退出并在原目录安装新版，然后重新打开。旧版可直接运行新安装包覆盖升级。便携版从发布页下载新版 ZIP。

## 机型支持

首次运行默认只读，也可以用 `QDeck.exe --no-elevate` 启动监控。在「概览 → 设备详情」查看模具和固件，在「设置 → 控制模式」查看调速状态。调速需要管理员权限、匹配机型档案且通过自检。

| 机型与固件条件 | 当前支持 |
| --- | --- |
| 雷神 911X · `NLXB` / `TP122` / EC `5.27` | 固件温度与转速监控，双风扇曲线已在实机验证。 |
| 神舟 S8 · `QNLXS` / `SP122` / EC `5.27` / SKU `0x30` / 协议 `0x010D` | 已验证固件身份与转速。复用 911X 双风扇档案，待 S8 实机验证调速和恢复。 |
| 雷神 ZERO 2023/2024 · `NLZD` / `TP186` / SKU `0x32` | 固件监控、键盘三区、Logo 和尾灯的单色控制测试档案。 |
| 雷神猎刃 16 · `NL5` / TP 系列 BIOS / SKU `0x33` 或 `0x35` | 固件监控、三风扇曲线、键盘三区和 Logo 的测试档案。风扇接管要求协议至少为 `0x0200`，每次运行需手动启用。 |
| 神舟战神 T10 Pro、七彩虹隐星 G16 Pro | 厂商和型号吻合时可识别为 NL5 家族，当前使用系统监控。 |

911X 与符合条件的 S8 优先使用随包的 `ec-probe`，通过双风扇读回检查后可启用跟随曲线。猎刃 16 测试档案使用原厂 `RW_GMWMI` 通道。其余未匹配调速档案的机器由固件管理风扇。ZERO 和猎刃 16 的灯光控制仍待对应真机验证，亮度和灯效目前用于界面预览。 [固件与通道说明](docs/固件协议.md)

## 性能模式与原厂控制台

- 可切换已安装的办公、游戏、狂暴电源方案。911X 和匹配的 S8 档案可在手动确认后联动固件档位。H45 与 HX 平台可共用档位入口，实际功耗限制由各机型的固件决定。 [性能档位分析](docs/逆向记录.md)
- 「设置 → 显示与文字」可打开原厂独显直连 / 混合模式入口。「设置 → 开机自启」可管理已识别的原厂登录任务。 [开机自启排查](docs/开机自启.md)

## 反馈

「概览 → EC 诊断 → 温控回放」可查看 Windows ACPI 13 或 15 事件前后各 15 秒内已保留的温度、风扇和同期操作记录。

新机型适配用「概览 → 设备详情」导出 JSON 适配包。EC 超时或运行异常用「设置 → 数据与诊断」导出报告，并附上当时的操作。可以提交 Issue，也可以从「设置 → 关于 QDeck」联系作者。 [提交 Issue](https://github.com/youjin304/QDeck/issues)

## 维护与构建

界面入口在 [qdeck_520.py](qdeck_520.py)，机型与传感器在 [qdeck_hardware.py](qdeck_hardware.py)，风扇控制在 [qdeck_ec.py](qdeck_ec.py)。构建前按清单准备 LibreHardwareMonitor 和 NBFC 组件。 [打包配置](qdeck_520.spec) · [NBFC 依赖](qdeck_probe_files.py)

当前桌面版使用 PySide6，打包配置排除了 Tkinter。仓库中的 `fan_control*.py` 和 `qdeck_qt/` 是历史实现。

```powershell
python -m pip install PySide6-Essentials==6.8.3 PyInstaller pythonnet Pillow
python -m unittest discover -s tests
python -m PyInstaller --distpath dist/local-build qdeck_520.spec
powershell -NoProfile -ExecutionPolicy Bypass -File installer/build_setup_520.ps1 -ReleaseDir dist/local-build
```

[风扇曲线设计](docs/风扇曲线设计.md) · [历史 README](https://github.com/youjin304/QDeck/blob/974b0778d469696ec6794c6d2475564fab3cd95d/README.md)

项目使用 MIT 许可，各第三方组件的授权见 [LICENSE](LICENSE)。
