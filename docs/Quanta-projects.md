# 广达笔记本开源项目与机型证据

2026-12-29 核对。以 GitHub 的 RW_GMWMI、GMWMI、NLXB、QNLXS、NL5、Quanta、厂商品牌和型号为线索，检索风扇、监控、供电、限充、灯光和 Linux 驱动。下列 38 个仓库均查阅了项目说明，关键结论另对照源码或测试。范围包括同源分支、以其他模具为主但含相关接口的项目，以及供比较的硬件资料。未逐项验证许可证、运行二进制或穷尽其他托管站点。项目数量不能用作独立实测样本数。

## 5.37.2 采用的证据

- **雷神 911X**。同板同 BIOS 的 [Linux 驱动](https://github.com/cajlat1kkk/resources-thunderobot/blob/HEAD/thunderobot/dkms/thunderobot_profile.c) 将 0x2C / 0x2D 作为控制字节，0x2E / 0x2F 作为占空比。其 read_pwm 在自动状态读占空比，在手动状态使用控制值。因此不能据此判定手动目标等于实际转速。QDeck 仍从原厂 WMI 取 RPM，不增加周期寄存器读取。
- **神舟 SP122**。[FanPilot 的版本记录](https://github.com/KevinLi0w0/FanPilot#readme) 说明改用 QDeck 公开的温度与转速读取方法，保留寄存器调速。作者还同时改过休眠和异常处理，不能单独归因。记录中的 nvlddmkm 13 和 ACPI 13 分属不同提供程序。另见 [Q-Control 设备文件](https://github.com/czyj1145/Q-Control/blob/HEAD/ControlCenter/devices/hasee-qnlxs.json)，其中明确说明未做该机风扇写验证。保留 SP122 原档案。
- **神舟 SQ131**。[ECC 测试](https://github.com/buglyz/ecc/blob/HEAD/internal/gmwmi/protocol_test.go) 记录真实 513 回复的 SKU 48 和协议 269。其作者报告的 EC 通道采用 PawnIO，无法证明 QDeck 的 NBFC 组件在该机上同样稳定。
- **七彩虹 G15 24**。对照 Slate 的 [硬件识别](https://github.com/ShanyJin/Slate/blob/HEAD/src/Hardware.cs) 和 [接管流程](https://github.com/ShanyJin/Slate/blob/HEAD/src/Fans.cs)，限定 DQ121、13620H 和同一组固件回帧。两个新增组合仅作实验性风扇适配，见[固件协议](固件协议.md)。
- **雷神 ZERO**。单个项目的寄存器位置可作旁证。NLZD、NLZE、NLZF 分开识别，未按商品名批量开放旧固件寄存器写入。原厂自定义调速能力继续按实际回帧决定。
- **电池**。[Battery80 的兼容清单](https://github.com/gndb/Thunderobot-LieRen16-Battery80/blob/main/docs/COMPATIBILITY.md) 限定 R16 / NLYA / TP181。911X TP122 包的离线记录包含类似目标维护逻辑，三份镜像的相关区段一致，仅算一份固件证据。运行标识、维护与取消、拔插和唤醒行为仍需独立验证。没有新增充电写入。
- **跨平台差异**。Linux 内核的 ec_read / ec_write、Windows 原厂 WMI 与外部 EC 工具走不同路径。即使地址相同，仲裁和超时行为也不能直接类推。另见 [Casper Excalibur WMI 内核补丁](https://lists.openwall.net/linux-kernel/2024/07/13/316)。

## 911X、ZERO 与 Linux 实现

| 仓库 | 值得核对的内容 |
| --- | --- |
| [cajlat1kkk/resources-thunderobot](https://github.com/cajlat1kkk/resources-thunderobot) | 911X WildHunter G3XD，NLXB / TP122。附 Linux DKMS 驱动与风扇服务。 |
| [InkeyP/thunderobot-zero-fan-control](https://github.com/InkeyP/thunderobot-zero-fan-control) | ZERO 的控制字节、WMI 转速、FanControl 插件与 NBFC XML。缺少可覆盖所有 ZERO 年份的身份组合。 |
| [Mirr0ch1/thunderobot-zero-openclaw-minipc-fan-control](https://github.com/Mirr0ch1/thunderobot-zero-openclaw-minipc-fan-control) | ZERO 迷你主机改造案例。散热条件不同，单独列出。 |
| [Hollow468/thunderobot](https://github.com/Hollow468/thunderobot) | Linux 驱动与 CLI，关注 NLXB、NLZD、NLZE、NLY 的原厂方法。 |
| [juliordzcer/thunderobot-r16-linux](https://github.com/juliordzcer/thunderobot-r16-linux) | R16 / NLY，Linux 平台驱动、模式、灯光和 Fn 键。 |
| [aspidovss/open-uniwill-cc](https://github.com/aspidovss/open-uniwill-cc) | 单独查阅 Leishen 模块。R16 的 GMWMI 支持与该项目其他平台的电池能力分开。 |

## 神舟 QNLXS 与七彩虹 G15

| 仓库 | 值得核对的内容 |
| --- | --- |
| [KevinLi0w0/FanPilot](https://github.com/KevinLi0w0/FanPilot) | S8D6。v1.2 说明引用 QDeck，比较直接读取和 WMI 采样，记录睡眠唤醒与异常读数。 |
| [87380623czc/hasee-s8d6-ec-fan-control](https://github.com/87380623czc/hasee-s8d6-ec-fan-control) | SP122，i7-12650H / RTX 4060。作者报告上限和真实占空比的对照。 |
| [AlgorithmicQin/QNLXS-Fan-Control](https://github.com/AlgorithmicQin/QNLXS-Fan-Control) | SP122。硬件档案同时检查型号、CPU、PCI 身份及原厂环境。 |
| [dsx42/FanTuner](https://github.com/dsx42/FanTuner) | SP122。默认监控，用户决定是否启用控制。 |
| [buglyz/ecc](https://github.com/buglyz/ecc) | SQ131。GMWMI 采样、PawnIO 主通道、ec-probe 回退。 |
| [buglyz/FlowEC](https://github.com/buglyz/FlowEC) | 同作者 Rust 重写，整合任务栏监测。与 ecc 共享技术来源。 |
| [ShanyJin/ECC-Fan-control](https://github.com/ShanyJin/ECC-Fan-control) | 基于 ecc 的界面分支。 |
| [ShanyJin/Slate](https://github.com/ShanyJin/Slate) | G15 24 / DQ121。对照身份检查、双路接管和读回逻辑。引用 ecc 和 ECC-Fan-control。 |

## 多品牌控制中心、性能与电池

| 仓库 | 值得核对的内容 |
| --- | --- |
| [czyj1145/Q-Control](https://github.com/czyj1145/Q-Control) | 多品牌设备 JSON、WMI 命令和采样延迟。需逐个阅读设备文件中的验证范围。 |
| [huang2191/Q-Control](https://github.com/huang2191/Q-Control) | 同名协议资料，用于与前项对照，不重复计为独立样本。 |
| [MoeclubM/BetterNL5](https://github.com/MoeclubM/BetterNL5) | 复用控制中心组件，绕开性能计数器异常。 |
| [hxy113/BetterNL5](https://github.com/hxy113/BetterNL5) | 前项分支，报告神舟 T8 Pro / QNLYS 实测。 |
| [CreeperZZD/control-center-lite](https://github.com/CreeperZZD/control-center-lite) | 隐星 G16 2024，模式与灯光、原厂配置互通。 |
| [zhaoqiu1008-cyber/ThunderobotConsole](https://github.com/zhaoqiu1008-cyber/ThunderobotConsole) | 雷神 WPF 控制中心，监测与原厂接口。 |
| [anzx65/ThunderControl](https://github.com/anzx65/ThunderControl) | 雷神多供电状态与电源计划联动。 |
| [huangzhuoyue/LeishenCC](https://github.com/huangzhuoyue/LeishenCC) | R16 / TP162，三路风扇和原厂守护逻辑。 |
| [byJming/R16Studio](https://github.com/byJming/R16Studio) | R16 / NLY，后台调速与灯效管理。 |
| [gndb/Thunderobot-LieRen16-Battery80](https://github.com/gndb/Thunderobot-LieRen16-Battery80) | 猎刃 16 R16 / NLYA / TP181 的固定 80% 维护、取消及拔插后复查。 |
| [CreeperZZD/nahimic-guangda-port](https://github.com/CreeperZZD/nahimic-guangda-port) | 音效移植资料，可比较相近板型的音频子系统差异。 |

## Casper Excalibur 与相关接口

| 仓库 | 值得核对的内容 |
| --- | --- |
| [berkevnl/e-helper](https://github.com/berkevnl/e-helper) | Excalibur 控制面板，包含 RW_GMWMI 结构。 |
| [Hawkeye29/g870-kontrol-merkezi](https://github.com/Hawkeye29/g870-kontrol-merkezi) | G870 的 Windows WMI 面板。 |
| [msahhf/excalibur-control-center](https://github.com/msahhf/excalibur-control-center) | Linux 遥测和硬件控制，含 NLXB 资料。 |
| [Livicianaa/ArchLinux-Excalibur-Fan-RGB-control-panel](https://github.com/Livicianaa/ArchLinux-Excalibur-Fan-RGB-control-panel) | 作者列出 G870 / NLXB / CQ121。与 911X 主板字段相同，仍需区分品牌和 BIOS。 |
| [kagarimimi2026/excalibur-power-cli](https://github.com/kagarimimi2026/excalibur-power-cli) | 原厂程序集的电源档位和遥测分析。 |
| [kagarimimi2026/excalibur-lighting-driver](https://github.com/kagarimimi2026/excalibur-lighting-driver) | NLAK 系列键盘分区和 Windows 动态照明。 |
| [kagarimimi2026/windhawk-mods](https://github.com/kagarimimi2026/windhawk-mods) | NLAK 原厂控制中心行为调整。 |
| [qazryo/excalibur-control-center-rust](https://github.com/qazryo/excalibur-control-center-rust) | G770，Rust 实现，检查型号与 WMI 实例。 |
| [caglarw1/Excalibur-Fan-Control](https://github.com/caglarw1/Excalibur-Fan-Control) | G770 / NLAJ 的风扇控制资料。 |
| [Umvtt/controlcenter](https://github.com/Umvtt/controlcenter) | G911 的 32 字节请求、供电与控制状态。 |
| [emperorbug46/ExKontrol](https://github.com/emperorbug46/ExKontrol) | Excalibur 系列 WMI 通道识别。 |
| [efebedelcigil/nextcalibur-control-center](https://github.com/efebedelcigil/nextcalibur-control-center) | 同时涉及其他 ODM，按具体方法核对。 |
| [naevui/g770-hidden-bios](https://github.com/naevui/g770-hidden-bios) | G770 / NLAK 的静态固件资料，仅用于平台识别。 |
