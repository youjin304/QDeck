# QDeck Keyboard 实验驱动

独立的 Windows x64 KMDF 1.31 原型。工具可生成面向 Windows 11 的未签名包或不受信任的离线测试签名包，未在内核中运行，没有自动安装或卸载操作。5.37.1 主程序已接入接口探测和会话管理，不分发或安装内核包。请勿在日用设备上部署。

## 工作方式

只考虑 kbdhid 上方的设备级过滤，要求物理设备属于本机容器、固定不可移除且直接父设备为 ACPI。设备识别失败时保持放行。没有品牌、型号或固定集合数要求。当前不覆盖 PS/2、内接 USB 或无法确认归属的设备。

- 生成 INF 和启动会话时共用 KeyboardUsage.cs 的只读描述符检查。只绑定打字集合，保留仅报告左 Ctrl、左 Alt、Delete 的专用集合。任一内置键盘集合用途不明时拒绝操作，禁止复用原来覆盖全部集合的旧实验包。
- 每个匹配设备提供管理接口。设计上仅允许系统及管理员独占打开，命令只有启动、续期、释放，不提供读取或注入按键的接口。过滤期间丢弃按下事件，放行释放事件，避免跨越启用时刻的按键一直处于按下状态。仍需测试内外键盘同时按相同修饰键的行为。
- 实验窗口每 250 毫秒提交 Windows 启动时钟时间戳，队列满则停止。C# 要求前台外接 F8，拒绝超过或达到 750 毫秒的时间戳，每次续期重新确认外接实例及内置设备集合。只接受能一一对应的控制接口。部分成功时由守护程序释放已打开的句柄，内核另有过期保护。多个接口不是原子切换。
- 正常会话持续有效，无固定时长上限。驱动检查每批输入及续期时的中断时间，自最后一次有效续期起 1.5 秒失效。这里的 1.5 秒从内核最后收到续期算起，不能作为界面卡顿后恢复的端到端保证。关闭句柄、退出 D0、意外移除会撤销授权。过期后旧句柄不能重启会话。重启不保存禁用状态。
- 实验窗口和 F8 检查属于用户态保护。拥有管理员权限的其他程序可能直接打开接口。当前没有经过签名的客户端身份绑定。无线接收器在线无法证明实体键盘可用。

## 守护进程失联

每个内置键盘接口创建独立的单次 KMDF 定时器。创建失败时不接管输入。启动屏蔽时安排检查，正常续期只更新期限。回调在同一把锁下读取当前期限，只有授权仍有效时才按剩余时间再次安排。关闭文件时立即撤销所属会话。输入路径仍逐包检查时间，即使回调延迟也放行到期后的第一包。过期不会强行关闭其他进程持有的句柄，因此守护进程挂起时可能需要退出旧进程才能再次启动屏蔽。

主程序优先使用自研驱动的限时屏蔽。C# 完成所有接口续期才向界面报告 renewed。界面连续 1500 毫秒未收到确认时停止心跳，显示未确认恢复。可选 Interception 实验通道使用同一套外接验证和界面心跳，但没有自研驱动的内核到期保证。守护程序不调用 Windows PnP 禁用设备。

lab_build.py 还会运行 guard_fault_test.py。自有测试子进程发送模拟消息后停顿或被测试程序结束。父进程内的策略 DLL 保存两个虚拟接口的状态，执行与驱动相同的授权、过期和输入处理代码。分别模拟文件清理、清理缺失和定时回调延迟，验证到期后第一次按下与释放均通过且旧续期作废。测试不加载 SYS，不能证明真实 WDF 定时器调度、句柄清理及卸载行为。

## 外接键盘断开与重连

先连接外接键盘，再点验证。实验守护程序在接收 F8 前为每个外接候选注册 Windows 设备实例通知。F8 只认可本轮已经开始跟踪的设备。续期同时检查设备实例、物理分组和系统通知。已验证设备发生移除、重新枚举或重新启动时，本轮验证作废。重插后即使 Windows 复用相同实例 ID，也需要重新开始验证。其他外接设备的通知不影响已选设备。通知回调只记录失效状态，守护线程在退出时注销通知。未能注册通知的设备不能用于授权。

设计参考与边界如下。

- [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements/blob/main/src/apps/CoreService/include/core_service/daemon/device_grabber.hpp) 根据外接设备是否存在重新计算内置键盘状态。QDeck 另外要求本轮 F8 验证。
- [Kanata](https://github.com/jtroo/kanata/blob/main/src/kanata/windows/interception.rs) 按硬件标识选择或排除键盘。[AutoHotInterception](https://github.com/evilC/AutoHotInterception) 提醒重插及休眠可能改变设备编号。QDeck 不持久化驱动槽位。
- [微软 Kbfiltr 控制接口](https://github.com/microsoft/Windows-driver-samples/blob/main/input/kbfiltr/sys/rawpdo.c) 提供独立子设备思路。按 [WdfPdoInitAssignRawDevice](https://learn.microsoft.com/windows-hardware/drivers/ddi/wdfpdo/nf-wdfpdo-wdfpdoinitassignrawdevice) 使用专用类 GUID，并在设置安全描述符前明确请求自动生成设备名。

## 本地构建

使用微软 x64 MSVC 14.44，Windows SDK 与 WDK NuGet 10.0.28000.3231，包含 10.0.28000.0 头文件和库。还需要 x64 Python、PySide6 与 .NET Framework 4.x 编译器。在 app 根目录运行，路径按本机实验目录填写。

~~~powershell
D:/python/python.exe -B driver/QDeckKeyboard/lab_build.py --vc ../kbd-lab/ms/Contents/VC/Tools/MSVC/14.44.35207 --sdk ../kbd-lab/sdk.cpp/c --wdk ../kbd-lab/wdk.x64/c
D:/python/python.exe -B driver/QDeckKeyboard/window_test.py
~~~

输出位于本目录 build。lab_build.py 仅在实验守护程序中定义 QDECK_KMDF_LAB。主程序在「外设 → 键盘管理」使用内置 QDeck.Keyboard.exe 的 --qdeck 模式。主窗口事件循环提供心跳，托盘运行时继续续期，恢复、退出或外接连接变化时停止。独立窗口仅用于开发测试。测试在用户态加载策略测试 DLL，不加载 SYS。对当前可见的外接候选执行只读通知注册与注销测试，快速重插和同 ID 复用使用模拟测试。窗口测试使用离屏窗口，在等待 F8 时取消。

## 实验包和卸载检查

从 app 根目录运行。除头文件和库外需从同一 WDK 提取 tools、bin 和 build 下的验证及目录生成工具。构建脚本只在本地 build 下输出文件，不向 Windows 驱动存储添加包。

~~~powershell
D:/python/python.exe -B driver/QDeckKeyboard/package_test.py
D:/python/python.exe -B driver/QDeckKeyboard/package_lab.py --wdk ../kbd-lab/wdk.x64/c
D:/python/python.exe -B driver/QDeckKeyboard/audit_lab.py
~~~

inventory.ps1 只读枚举当前在场设备。package_lab.py 仅选择同一固定 ACPI 父节点下正常工作的内置 HID 键盘，拒绝重复、通用和与其他在场设备硬件 ID 或兼容 ID 冲突的目标。扩展 INF 按硬件 ID 匹配，不按设备实例匹配，因此无法排除日后接入同 ID 的设备。驱动仍需自行核对拓扑。其他机器或硬件组合需重新审查匹配清单，在签名前确定最终 INF。修改 INF 或 SYS 会使原目录签名失效。

InfVerif /w、/h 和 Inf2Cat 通过只说明打包检查通过。默认 CAT 未签名。audit.json 仅用来对照文件摘要，不作为发布信任依据。

## 离线回归与测试签名

input_path.h 为驱动与测试程序共用的输入回调。input_test.c 在用户态模拟时钟、锁和上游队列，覆盖所有 8 个事件的按下与释放组合、0 到 8 的队列容量、开启和关闭两种状态，共 4608 种组合。另测空批次、不同设备、队列重试、处理中撤销、到期边界。没有读取真实输入，无法覆盖内核并发、实际设备堆栈和蓝屏风险。

可选使用 Python cryptography 及 SDK 的 SignTool。为每次构建在内存中新建有效期 7 天的自签名测试证书和密钥。签 SYS 后生成 CAT，再签 CAT，不导出私钥，不导入系统证书。每次构建使用不同证书，未加时间戳。以下第二行的路径需换成本次输出目录。

~~~powershell
D:/python/python.exe -B driver/QDeckKeyboard/package_lab.py --wdk ../kbd-lab/wdk.x64/c --test-signtool ../kbd-lab/sdk.cpp/c/bin/10.0.28000.0/x64/signtool.exe
powershell.exe -NoProfile -File driver/QDeckKeyboard/verify_lab.ps1 -Lab <本次实验包目录>
~~~

verify_lab.ps1 核对本地清单、嵌入的 CMS 签名和公钥证书。此项不验证系统信任链，不能替代正式签名、内核加载或卸载验证。Windows 拒绝信任该实验包是预期行为。不要把测试证书添加到日用系统。

在隔离测试机上，安装前把 audit_lab.py 的标准输出以 UTF-8 保存为 before.json，确认退出码为 0。卸载并按需重启后，在同一台测试机上运行 audit_lab.py --compare before.json。出现服务、设备类、系统驱动文件、驱动存储、已发布 INF、已连接键盘栈残留或键盘类过滤器变化时返回非零。工具只报告，不执行清理。未连接设备的历史记录、事件日志以及其他系统缓存不在检查范围内。

## 进入实机验证前

自研包通过签名和兼容性验证后，安装器才默认下载。下载与安装分开，核验发布方、包摘要和目录签名，离线时仍可安装主程序。安装器和软件内都应提供驱动卸载入口。先释放会话，再按已记录的包身份和设备绑定核对归属，使用 Windows 支持的驱动包移除接口处理。卸载主程序时也要处理本次安装所拥有的驱动，核验设备绑定、驱动存储和服务状态，明确报告重启要求。不得批量清空键盘类过滤器、删除共享驱动或直接删 SYS。参见[微软设备与驱动包卸载说明](https://learn.microsoft.com/windows-hardware/drivers/install/how-devices-and-driver-packages-are-uninstalled)。

在具有独立恢复控制台的隔离环境中准备签名和仅绑定目标设备的测试包。先验证驱动加载及卸载、过滤顺序、PDO 权限、设备父子关系、正常输入直通和 Driver Verifier。禁止整类键盘注册。确认普通用户打不开控制接口，外接设备不创建接口。再验证 F8、按键释放、外接拔出、守护程序与 GUI 各自挂起、睡眠、快速启动、锁屏、部分接口失败和设备重枚举。未完成上述验证前不进入正式安装器。

参考 [微软 HID 客户端驱动说明](https://learn.microsoft.com/windows-hardware/drivers/hid/keyboard-and-mouse-hid-client-drivers) 和 [Kbfiltr 示例](https://github.com/microsoft/Windows-driver-samples/tree/main/input/kbfiltr)。
