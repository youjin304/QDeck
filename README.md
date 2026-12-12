# QDeck

**广达第三方控制台 · Windows x64**

监控 CPU、GPU、风扇和显存，查看历史曲线并导出 CSV。支持按机型使用自定义风扇曲线、切换性能档位、管理触摸板和内置摄像头。

## 下载

**当前版本 5.36** · [安装版](https://github.com/youjin304/QDeck/releases/download/v5.36/QDeckSetup.exe) · [便携版](https://github.com/youjin304/QDeck/releases/download/v5.36/QDeck-5.36-portable.zip) · [更新记录](https://github.com/youjin304/QDeck/releases)

安装版直接运行 `QDeckSetup.exe`。便携版完整解压后运行 `QDeck.exe`。两个包均包含运行依赖和 `ec-probe`，可直接使用随包组件。

从 5.35.4 起，安装版可在「设置 → 关于 QDeck」检查 GitHub 更新并点击「立即更新」。QDeck 会下载、校验、退出并在原目录安装新版，然后重新打开。旧版可直接运行新安装包覆盖升级。便携版从发布页下载新版 ZIP。

## 机型支持

5.36 无需安装原厂 ControlCenter。QDeck 通过广达固件报告的 SKU 和协议版本识别机型，即使主板显示为 `TYPE2PROJECTNAME` 也能尝试匹配。缺少原厂品牌配置时，QDeck 会读取系统厂商和产品名。无法确认品牌时默认隐藏可选 Logo 灯。

打开「概览 → 设备详情」查看匹配结果。首次运行默认只读，身份复核失败时使用系统监控。

| 功能 | 识别条件 |
| --- | --- |
| 原厂风扇曲线 | 已识别 SKU `0x30–0x3F`、协议至少 `0x0200` 且未配置 Casper。仅 `0x34/0x35` 使用三风扇流程。接管需要管理员权限、手动启用和固件控制权确认。 |
| 寄存器调速 | 随包提供 `ec-probe`。雷神 911X（NLXB、TP122、EC 5.27）和神舟 S8（QNLXS、SP122、EC 5.27）保留专用寄存器检查。S8 调速和交还仍待实机验证。 |
| 灯光 | 分别判断键盘分区、Logo 和尾灯。单色键盘也可能有独立的外壳灯。911X 和 S8 禁止软件灯控。亮度和灯效仅用于预览。 |
| 显卡 | 「设置 → 显卡模式」提供独立固件切换（实验性），可选择核显、混合或独显。支持动态显示的机器使用 Windows 内屏输出。 |

识别规则经过三份原厂控制台离线对照。每台机器的实际调速、灯光和显卡切换结果仍需实机验证。[固件与通道说明](docs/固件协议.md)

## 性能模式与原厂控制台

- 办公、游戏、狂暴优先使用对应的原厂 Windows 电源方案。缺少某档时，首次切换到该档会复制「平衡」方案（缺失时复制当前方案），创建独立的 QDeck 方案。此后复用该方案，保留用户修改。
- QDeck 方案调整 Windows 处理器加速策略，无法保证特定瓦数。固件档位联动需另行开启并通过协议和读回检查。[性能档位分析](docs/逆向记录.md)
- 显卡切换无需安装或启动原厂控制台。先退出控制台，将风扇切回只读监控并保存工作，再点击「检测显卡模式」。查询可能更新 EC 或 CMOS，因此启动和打开设置页时均不查询显示模式。
- 旧款机器切换核显可能立即停用独显及配套驱动，请先退出占用独显的程序并拔下外接显示器。遇到需要重启的切换，QDeck 会提示手动重启。重启后请重新检测结果。
- 显卡功能已通过模拟测试，尚未在真机验证。遇到驱动恢复提示时，请先检查设备管理器中的 NVIDIA 显卡和平台控制器，勿重复提交。
- 「设置 → 开机自启」可管理已识别的原厂登录任务。 [开机自启排查](docs/开机自启.md)

## 反馈

「概览 → EC 诊断 → 温控回放」可查看 Windows ACPI 13 或 15 事件前后各 15 秒内已保留的温度、风扇和同期操作记录。

新机型适配用「概览 → 设备详情」导出 JSON 适配包。EC 超时或运行异常用「设置 → 数据与诊断」导出报告，并附上当时的操作。可以提交 Issue，也可以从「设置 → 关于 QDeck」联系作者。 [提交 Issue](https://github.com/youjin304/QDeck/issues)

## 维护与构建

界面入口在 [qdeck_520.py](qdeck_520.py)，机型档案和固件权限在 [qdeck_hardware.py](qdeck_hardware.py)，风扇控制和历史记录在 [qdeck_ec.py](qdeck_ec.py)。构建前按清单准备 LibreHardwareMonitor 和 NBFC 组件。 [打包配置](qdeck_520.spec) · [NBFC 依赖](qdeck_probe_files.py)

5.36 将采样移到独立的 C# 进程 `QDeck.Sampling.exe`。它随监控启动，通过标准输入输出与主程序通信，负责定时、解码和采集。Python 保留机型校验、固件互斥、风扇策略和历史记录。采样进程按机型再次检查命令和灯区。运行源码和测试前需在 `data` 中放置 `LibreHardwareMonitorLib.dll`。 [通信接口](qdeck_sampling.py) · [采样进程](native/SamplingHost.cs) · [CPU](native/CpuMetrics.cs) · [GPU](native/GpuMetrics.cs) · [备用温度](native/HardwareMonitor.cs)

用 `QDeck.exe --sim` 预览界面。模拟和基准测试均禁用固件通道，CPU 和 GPU 频率等系统指标仍可取自本机。「内存占用」和基准报告合计主程序与采样进程，工作集相加可能重复统计共享页。

用 `QDeck.exe --sim --tray` 验证托盘启动。只读启动时，若没有绑定全局快捷键、启用按键屏蔽或风扇模式联动，由 C# 采样进程先显示托盘图标。第一次操作图标时才加载 Qt，并沿用同一份历史记录。图标注册失败时回退到 Qt。打开过主窗口后再收起，Qt 仍驻留内存。

隐藏窗口后，后台继续按原间隔采集历史记录和检查保护状态，暂停查询仅用于界面显示的显存和利用率。电源联动保留 3 秒检查间隔。Windows 默认使用 GDI 绘制字体，中文界面默认使用微软雅黑，数字保留等宽字体。

在 Windows 构建机安装 `psutil` 后，可以用以下命令对照本地的三个便携包。每次采集请指定新的结果目录，避免复用配置或覆盖记录。

```powershell
python tools/check_resource_budget.py build/bench-536 5.36-monitor 5.35 5.35.9 --collect
```

每版模拟运行三轮，依次打开页面、切换主题并收起窗口。工具比较前 24 秒的整机 CPU 占比，以及工作集、私有工作集和私有提交的峰值，取三轮中位数。任一指标降幅不足 25% 时返回 1。去掉 `--collect` 可复核已有结果。这项测试不包含直接启动到托盘的场景。

### C# 温控窗口（5.36 本地模拟版）

`QDeck.Monitor.exe` 可单独运行，双击打开概览，传入 `--tray` 可直接收进托盘。若 Windows 无法注册托盘图标，窗口会保持可见。温度为模拟数据，电量、内存、显存、频率和功耗来自可用的系统接口。每 5 秒采样，历史页保留最近 480 条记录，支持导出 CSV。窗口关闭时退出。

这个预览共用现有采样代码，未编入固件读写、风扇调速和硬件控制模块。它与 PySide6 完整版分开打包。以下命令在 Windows 上构建并验证截图与 CSV，然后单独对比两个版本打开概览 24 秒的开销。比较工具需要 `psutil` 和对应的本地便携包。概览测试不能代替完整界面测试。

```powershell
python native/build.py --monitor dist/v5.36-native/QDeck --smoke
python tools/compare_overview.py build/overview-536 5.35 5.36-native
```

### 完整桌面版

当前桌面版使用 PySide6，打包配置排除了 Tkinter。仓库中的 `fan_control*.py` 和 `qdeck_qt/` 是历史实现。

从 5.35.9 起，Windows 内屏切换由 [C# 模块](native/DisplayMux.cs) 按需执行。构建机需提供包含 `DisplayMuxDevice` 的 Windows 11 WinMetadata 和系统 .NET Framework 64 位编译器。运行源码首次检测时自动编译，安装版与便携版已包含编译好的模块。

```powershell
python -m pip install PySide6-Essentials==6.8.3 PyInstaller Pillow
python -m unittest discover -s tests
python -m PyInstaller --distpath dist/local-build qdeck_520.spec
powershell -NoProfile -ExecutionPolicy Bypass -File installer/build_setup_520.ps1 -ReleaseDir dist/local-build
```

[风扇曲线设计](docs/风扇曲线设计.md) · [历史 README](https://github.com/youjin304/QDeck/blob/974b0778d469696ec6794c6d2475564fab3cd95d/README.md)

项目使用 MIT 许可，各第三方组件的授权见 [LICENSE](LICENSE)。
