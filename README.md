# QDeck

广达第三方控制台 · Windows x64

QDeck 面向广达模具及其固件组合，提供温度与风扇监控、按档案开放的风扇曲线、性能档位、外设设置和 EC 诊断。

## 两套风扇调控通道

- **原厂固件通道（`RW_GMWMI`）**。QDeck 用 `518`（`0x0206`）查询和交接风扇控制权，用 `517`（`0x0205`）下发转速目标。猎刃 16 测试档案要求固件自检通过，且原厂自定义风扇协议至少为 `0x0200`，然后由用户手动开启测试。[原厂协议与机型判断](docs/固件协议.md#官方控制台按机型切换灯区)
- **外部 EC 通道（`ec-probe`）**。雷神 911X 的原厂 WMI 入口缺少 `518` 处理分支，QDeck 通过随包提供的 NBFC `ec-probe` 控制双风扇。神舟 S8 的测试档案也使用这条调速通道，需通过固件身份校验和两路 EC 寄存器读回自检。两种机型的温度和转速仍可从原厂 WMI 读取。[911X 固件表核查](docs/固件协议.md#911x-固件表核查)

QDeck 按机型档案选择通道。未匹配调速档案的设备只提供监控，风扇由本机固件调度。

## 下载与安装

当前发行版为 **5.35.3**。[更新记录](https://github.com/youjin304/QDeck/releases/tag/v5.35.3) · [全部版本](https://github.com/youjin304/QDeck/releases)

| 下载 | 使用方式 |
| --- | --- |
| [安装版](https://github.com/youjin304/QDeck/releases/download/v5.35.3/QDeckSetup.exe) | 运行 `QDeckSetup.exe`。 |
| [便携版](https://github.com/youjin304/QDeck/releases/download/v5.35.3/QDeck-5.35.3-portable.zip) | 解压整个 ZIP，在解压后的 `QDeck` 文件夹中运行 `QDeck.exe`。 |

两种发行包都带有 Python、Qt、LibreHardwareMonitor 和 **NBFC 1.6.3 命令行组件**（含 `ec-probe.exe` 与 `nbfc.exe`），可直接使用随包组件。已安装的 NBFC 路径也是 `ec-probe` 的兼容查找位置。固件调速需要管理员权限和对应通道通过自检。

只查看监控时，可在程序目录运行 `./QDeck.exe --no-elevate`，以只读模式启动。

## 机型与固件支持

在「概览 → 设备详情」核对系统识别的机型、主板、BIOS 和 EC。表中的商品名用于查找常见组合。QDeck 根据模具对应的系统标识、机型档案中的固件条件和自检结果放行控制。使用相同板号的其他品牌或批次，仍需满足档案条件。

| 模具或系统识别码与档案条件 | 监控与风扇 | 灯光 | 验证情况 |
| --- | --- | --- | --- |
| **`NLXB`** · 雷神 911X / `TP122` / EC `5.27` | 固件温度与转速监控。通过 `ec-probe` 跟随双风扇曲线。 | QDeck 灯光控制关闭 | 作者实机验证过双风扇调速 |
| **`QNLXS`** · 系统机型标识，见于神舟 S8 / `SP122` / EC `5.27` / SKU `0x30` / 协议 `0x010D` | 原生 WMI 温度与转速监控。固件身份符合且两路寄存器读回通过后，本次会话可手动使用 `ec-probe` 测试双风扇曲线。 | QDeck 灯光控制关闭 | 已取得真机固件身份和转速。曲线接管待实机复测 |
| **`NLZD`** · 雷神 ZERO 2023/2024 / `TP186` / 可识别的 EC 版本 / SKU `0x32` | 原生 WMI 监控测试档案，风扇由固件调度。 | 键盘三区、尾灯、Logo 的单色写入测试 | 待对应真机验证 |
| **`NL5`** · 雷神猎刃 16 / TP 系列 BIOS / 可识别的 EC 版本 / SKU `0x33` 或 `0x35` | 原生 WMI 监控测试档案。固件自检通过且协议至少为 `0x0200` 时，可在每次启动后手动测试三路风扇接管。 | 键盘三区、Logo 的单色写入测试 | 待对应真机验证 |
| **其他组合** | `QNLXS` 可在固件身份与温度自检通过后使用固件监控。其他未匹配档案使用系统监控，风扇由固件调度。 | 关闭 | 七彩虹 G15、其他神舟 S8/S9、其他品牌 NL5 等尚无单独确认的控制档案 |

新配置默认使用「只读监控」。开启曲线前，在「设置 → 控制模式」查看通道状态。S8 的测试档案要求先退出原厂控制台再开启跟随曲线。固件温度自检未通过时，程序可使用 LibreHardwareMonitor 做系统监控，具体读数取决于本机可用的传感器。

## 与原厂 Demo / ControlCenter 的关系

| 能力 | QDeck 5.35.3 的实现 |
| --- | --- |
| **监控与自定义风扇** | QDeck 直接使用匹配档案的硬件通道，无需打开原厂界面。见[两套风扇调控通道](#两套风扇调控通道)。 |
| **办公 / 游戏 / 狂暴** | QDeck 可以切换已安装的原厂 Windows 电源方案。911X 和匹配的 S8 档案还提供「性能联动」，需用户开启并手动确认，固件档位由机型和协议校验限制。S8 的实机写入效果待验证。 |
| **键盘、Logo 和尾灯** | 匹配的 ZERO、猎刃 16 档案通过原生 WMI 自检后，管理员可手动写入指定灯区的单色。原厂进程正在运行时，QDeck 会拦截灯光写入。亮度、灯效和恢复默认目前只作用于界面预览。公开发行包中的灯区卡片会提示「预览图不可用」。 |
| **独显直连 / 混合模式** | 检测到官方控制台时，「设置 → 显示与文字」提供入口。切换和重启提示由原厂控制台处理。 |
| **原厂托盘自启动** | 「设置 → 开机自启」可查询、关闭或恢复已识别的官方登录与解锁任务。需要管理员权限，并校验任务指向的程序。 |

固件写入按机型档案和命令白名单放行。911X 曾在跨机型测试灯光命令时出现键盘异常，因此该档案保持灯光控制关闭。对应的原厂功能判断和固件核查记录见 [固件协议](docs/固件协议.md#官方控制台按机型切换灯区)。

原厂 Demo 的三档由本机固件执行。911X（H45）和采用 HX 55 W 处理器的机型可以共用档位入口，具体 CPU / GPU 功耗限制由各自的固件策略决定。QDeck 暂未提供跨机型的功耗墙显示或自定义。参见 [性能档位分析](docs/逆向记录.md)。

## 当前限制与验证情况

- **轮询开销**。911X 档案的默认采样间隔是 4 秒。只读模式默认关闭风扇寄存器轮询。配置里的 `read_ec_in_readonly` 打开且通道可用时，每轮会分别为两路风扇启动一次 `ec-probe`。长期运行的 CPU 开销尚无公开基准。
- **测试覆盖**。机型识别和适配包可用 `python -m unittest discover -s tests` 离线验证。发行验证还包括模拟运行、打包检查，以及机型表中标出的实机测试。调速和交还控制权的效果需对应真机确认。
- **机型档案**。运行时按档案校验机型、固件和允许的命令，具体条件见上表。各机型的验证记录与恢复方法目前仍分布在代码和协议文档中，档案尚未统一记录这些证据。[机型档案](qdeck_hardware.py) · [风扇控制与恢复](qdeck_ec.py) · [固件记录](docs/固件协议.md)

## 反馈与机型适配

- 在「概览 → 设备详情」可查看模具判定依据并导出机型适配包。JSON 包含机型、主板、BIOS / EC、CPU / GPU、已取得的固件身份和自检状态。适配包在本地保存，由用户选择是否分享。遇到 EC 超时等运行问题，可另在「设置 → 数据与诊断」导出完整诊断报告。[提交 Issue](https://github.com/youjin304/QDeck/issues)
- 「设置 → 关于 QDeck」可打开发布页、检查更新，或联系作者。邮件草稿可编辑，最近 EC 日志由用户选择是否加入。

## 源码与构建

当前界面使用 PySide6，硬件相关代码使用 Python.NET、固件 WMI 或 LibreHardwareMonitor。Qt 的入口为 [qdeck_520.py](qdeck_520.py)，机型档案在 [qdeck_hardware.py](qdeck_hardware.py)，风扇控制在 [qdeck_ec.py](qdeck_ec.py)。

自行构建前，按打包清单准备 LibreHardwareMonitor DLL 与 NBFC 1.6.3 命令行组件。打包配置列明文件位置和插件目录。[打包配置](qdeck_520.spec) · [NBFC 依赖清单](qdeck_probe_files.py)

```powershell
python -m pip install PySide6-Essentials==6.8.3 PyInstaller pythonnet Pillow
python -m PyInstaller --distpath dist/v5.35.3 qdeck_520.spec
powershell -NoProfile -ExecutionPolicy Bypass -File installer/build_setup_520.ps1
```

模拟运行与内存测量可使用独立配置，报告包含工作集和私有提交量。

```powershell
./dist/v5.35.3/QDeck/QDeck.exe --sim --benchmark --config build/qdeck-bench.json --memory-report build/qdeck-memory.json
```

| 深入阅读 | 内容 |
| --- | --- |
| [固件协议](docs/固件协议.md) | 机型校验、原厂分支和 911X 固件表核查 |
| [性能档位分析](docs/逆向记录.md) | Windows 电源方案与固件功耗档位 |
| [风扇曲线设计](docs/风扇曲线设计.md) | 曲线设计与实测背景 |
| [开机自启排查](docs/开机自启.md) | 旧版任务计划程序排查记录 |
| [历史 README](https://github.com/youjin304/QDeck/blob/974b0778d469696ec6794c6d2475564fab3cd95d/README.md) | 旧 Tk 版界面、命令行与早期实测记录 |

项目使用 MIT 许可。NBFC、LibreHardwareMonitor 等组件的来源和各自许可列在 [LICENSE](LICENSE)，发行包也附带 NBFC 许可文本。
