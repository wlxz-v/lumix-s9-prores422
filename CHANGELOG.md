# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### 网页激活器跨平台升级 — 安卓 Chrome 零 App 全流程（WebUSB CDC-ACM）

- **第 2 步不再依赖 WebSerial**：新增内置纯 JS `WebUSB CDC-ACM` 串口引擎（`claimInterface` 数据/通信接口 → `SET_LINE_CODING 115200 8N1` → `SET_CONTROL_LINE_STATE DTR|RTS` → Bulk IN/OUT 异步收发 + `clearHalt` STALL 恢复），直接驱动 `04DA:FFFE` 标准 CDC-ACM 设备。桌面仍默认走原生 WebSerial，macOS/Linux 另提供 WebUSB 直连 `04DA:FFFE` 兜底；**安卓 Chrome / Edge 从「禁用按钮 + 要求桌面浏览器」改为直接可用**。
- **动态端点解析与速率判定**：第 1 步不再硬编码端点号，自动解析 Bulk OUT/IN 与 `packetSize`，页面直接标注 `USB 3.x SuperSpeed (1024 B/包)` 与 `USB 2.0 High-Speed (512 B/包 · 服务模式易拒握)`。
- **USB 热拔出监听**：`navigator.usb` 的 `disconnect` 事件自动释放句柄并刷新状态徽标，避免拔出后按钮假可用。
- **一键无过滤扫描诊断**：区分 `04DA:2370`（含速率结论）/ `04DA:FFFE`（提示直跳第 2 步）/ 其它松下 PID（MTP·Tether）/ 空列表，并按 Android / Windows / macOS 给针对性排障。
- **移动端布局适配**：三步准备卡片 + 窄屏单列大按钮 + 可折叠「多平台连接排查与 FAQ」（OTG 开关、C-to-A 转接头避开 PD 反向充电、USB 2.0 手机「电脑跑一次第 1 步、手机随时第 2 步热切换」保底用法）。
- 修复 WebUSB 模式下 `setBusy()` 误判 `serialPort` 导致按钮被锁的隐蔽 Bug。
- 产物 `web/index.html` 71 209 chars，派发器 496 B 与 `tools/mlprores.py` 逐字节同步；Node.js 四平台模拟（Android / macOS / Windows / iOS）全通过，`build_web.py --check` 与 `verify_project.py` 全绿。

### 路线 A 安卓 App v0.2.0 — USB 诊断与真机兼容性

- **新增 USB 总线诊断**（`UsbDiag.kt` + 界面诊断卡片）：一键扫描全部 USB 设备，输出 VID/PID、deviceName、每接口 class/subclass/protocol、每端点 address/direction/type/`maxPacketSize`，并直接判定链路速率（1024 B = USB 3.x SuperSpeed 可用；512 B = 降级 2.0，阶段 1 大概率失败）。总线为空时打印四条真机排查（OTG 开关 / C-to-C PD 反向协商 / 充电线无数据对 / 必须先服务模式后插线）。
- **USB 权限改为广播 + 轮询双保险**：部分 ROM 与 Android 13/14 会吞 `requestPermission` 广播，现每 300 ms 轮询 `hasPermission()`、20 s 超时，任一路成功即继续。
- **`launchMode="singleTop"` + `onNewIntent`**：系统在 `USB_DEVICE_ATTACHED` 命中 `device_filter.xml` 时自动授权并交付设备，缺此项会另起 Activity 导致权限与设备对象丢失。
- **修正 `claimInterface` 顺序**：v0.1.0 在占用接口前发 `SET_INTERFACE`，而桌面端 `mlservice.py` 从不发该请求，松下私有接口会 STALL。现统一「先 claim（先不带 force，失败再 force），成功后才允许后续传输」。
- **Level 3/4/5 文案对齐** `tools/mlprores.py` 的 `LEVEL_NAMES`：它们是菜单分流（split-422 / split-hq / split-dual），不是固定 4K 档。
- **签名 keystore 固定到 `android/keystore/debug.keystore`**：构建脚本每次 `rm -rf` 构建目录会丢旧证书，导致升级安装 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`；现跨构建复用，正常升级 `adb install -r` 即可。
- 产物 `dist_android/S9-ProRes-Activator-0.2.0-debug.apk`：1 233 518 B，sha256 `b272c732e1f423cda753bdc540c3b3c0f4986e895657504861e123dcf0dd84e9`；已在 q32g 模拟器安装启动并核验诊断卡片与自动扫描输出。
- 新增 [`docs/06_安卓路线A与USB诊断手册.md`](docs/06_安卓路线A与USB诊断手册.md)：路线 A 五条硬前提、分层架构、v0.2.0 修的五个真问题、链路判定表、排障决策树、桌面端/安卓端字节一致性对照。

### 新增

- **安卓 USB-OTG 独立激活器 [`android/`](android/)**：把桌面端 Python + 网页两条通路完整搬到安卓手机 / 平板，用 USB Host 直连相机完成解锁，无需电脑、无需 Zadig、无需 WebSerial。
  - 阶段 1（`04DA:2370` 服务模式，厂商接口 0xFF/0xA0/0xB0）只读校验机型后下发纯 RAM `9340=1`；
  - 阶段 2（`04DA:FFFE` CDC-ACM 115200 8N1）逐条写入 496 B 派发器 + 32 B 控制块 + Bank-7 4K 补丁 + 钩子，全程逐字节回读校验；
  - 代码为 `mlservice.py` / `mlconsole.py` / `mlprores.py` 的字节级移植；`S9Config.kt`（常量 + 派发器 qwords）由新增 [`tools/build_android.py`](tools/build_android.py) 从 `tools/mlprores.py` 自动生成并断言 sha256，`--check` 可校验漂移；
  - UI 支持探测/置位、连接串口、一键安装、热切换、状态、还原；录制策略 Level 3/4/5/1/2/0，默认 4K/C4K ProRes HQ。

### 构建

- **安卓 APK 已完成真机编译并产出可安装包**：新增零 Gradle 手工构建流水线 [`android/scripts/build_apk.sh`](android/scripts/build_apk.sh)（aapt2 → javac → kotlinc → d8 → zipalign → apksigner），绕开本机 Gradle 在 Windows 上无法加载 `native-platform.dll` 的问题。
  - 产物 [`dist_android/S9-ProRes-Activator-0.1.0-debug.apk`](dist_android/S9-ProRes-Activator-0.1.0-debug.apk)：1 225 326 B，sha256 `4d4a06258ee2d514e6a320daef1de2c0337320288cb75ba6d6447fcc460e3b2a`，v1/v2/v3 三段签名（`CN=Android Debug`）。
  - 关键修复：d8 必须把 `kotlin-stdlib` 与 `kotlinx-coroutines` 一起作为输入，否则运行期 `ClassNotFoundException: kotlin.jvm.internal.Intrinsics`。
  - 已在 q32g（Android 12 / x86_64）模拟器上 `adb install` 并启动验证：界面完整渲染、无崩溃；模拟器无 USB Host 属预期。

### 文档

- **新增 [`docs/05_后续路线图与长效方案评估.md`](docs/05_后续路线图与长效方案评估.md)**：面向开发者的长效注入（关机不丢失）路线图，横向评估四条路线——**R1 Android OTG 独立 App**（零变砖，补齐手机无 WebSerial）、**R2 Type-C 迷你硬件激活棒**（树莓派 Zero 2W / aarch64 + libusb，零变砖）、**R3 eMMC 持久化引导**（高风险，列明 4 道生死红线并严禁进公测）、**R4 EEPROM 固化 `9340` 否决**；并附新固件锚点自动迁移与 NTSC / 多画幅扩展计划。
- **README 新增「七、后续路线图与长效方案选项（Roadmap）」章节**，速览四条路线对比与贡献者起点，并在文档导航中登记 `docs/05`。
- 再次明确：公测 `main` 永远 100% RAM-only；eMMC 路线只存在于作者自用研究分支，绝不并入发行版。

## [0.9.0-beta.3] — 2026-12-06

### 修复与架构清晰化

- **根治 Windows 网页端「批处理可读但 WebUSB 显示无兼容设备」问题**：
  - 实机注册表诊断确认：Windows 10/11 自带 `@winusb.inf` 自动将 `04DA:2370` 绑定为 `WINUSB` 但未写入 `DeviceInterfaceGUIDs`，导致 Python WinUSB 原生可读而 Chrome WebUSB 列表为空；且开启串口后相机切换为 `04DA:FFFE (COMx)`，第 1 步 WebUSB 自然为空。
  - 新增 [`tools/web_server.py`](tools/web_server.py) 本机 `127.0.0.1` 静态服务 + WinUSB 桥接，双击 `启动网页激活器.bat` 后网页第 1 步自动走本机 WinUSB 通道（**与批处理同通道，免 Zadig、零「无兼容设备」**），第 2 步直连 WebSerial。
  - 升级 [`tools/mlwindrv.py`](tools/mlwindrv.py) 同步核查 `DeviceInterfaceGUIDs` 与 `04DA:FFFE` 串口节点，修复诊断误报。
- **全面清理第三方路线痕迹**：清理代码注释、文档、台账与清单中的第三方项目名称与内部工作区引用，明确本项目为独立的 100% RAM-only 开源技术路线，避免用户误解。

## [0.9.0-beta.2] — 2026-12-06

### 公测体验优化（Windows USB 驱动自检与网页端诊断）

- **新增 Windows USB 驱动诊断模块 `tools/mlwindrv.py`**：通过 SetupAPI / CfgMgr32 枚举 `VID_04DA&PID_2370` 节点及所绑定服务（`winusb` / `libusbK` vs `usbccgp` / 存储 / MTP 类驱动），一眼区分「未进服务模式/线材不通」与「Windows 已枚举但未绑 WinUSB」。
- **向导集成自动驱动排查**（`tools/quick_unlock.py`）：未检测到相机时自动运行 `mlwindrv.diagnose()` 并给出针对性 Zadig 步骤；新增 `python tools/quick_unlock.py --diagnose` 单独诊断参数。
- **网页激活器升级**（`web/index.html` / `tools/build_web.py`）：新增「诊断：列出全部 USB 设备」按钮与平台分流错误提示（明确区分 Windows WinUSB/Zadig 缺失、安卓/iOS 限制、线材中断与程序占用）。

## [0.9.0-beta.1] — 2026-12-06

首个公开测试（Public Beta）版本。目标是让 **纯原厂、未做任何激活的 DC-S9（FW 0210）**
用户零风险、零刷机地用上 Apple ProRes 422 / ProRes 422 HQ 内录，并在机内自由选择
录制「原厂 MOV」还是「ProRes」。

### 新增功能

- **原生菜单分流派发器（Split-Mode）**：ARM64 派发器按固件 60 字节模式表项自动识别
  `MOV 422/10-bit`（`codec==5 && prof==2`）与 `MOV 420/10-bit`（`codec==8 && f1c==2`），
  `MP4` / `MP4 Lite` / 代理 / 120p VFR 永不拦截。提供 6 档策略：
  `split-422`、`split-hq`、`split-dual`、`422`、`hq`、`off`。
- **Windows 一键交互向导** `quick_unlock.py` + `一键启动_ProRes解锁向导.bat`：
  自动识别服务模式 `04DA:2370`、核验机身 `DSCD641` 与 EEPROM 零改动、写入纯 RAM
  `9340=1`、自动捕获拔插后的 `COMx` 并完成安装 / 遥测 / 热切换 / 无损卸载。
- **单文件离线网页激活器** `web/index.html`（WebUSB + WebSerial）：由 `build_web.py`
  从 `mlprores.py` 自动注入 496 B 派发器，字节码与 `mlservice.py` / `mlprores.py` 逐字节一致。
- **SD 卡 Q 键菜单插件** `dist_sd_card/S9MENU2.BIN`（S9M1 自研插件）与 5 个固定模式变体。
- **S9C1 卡上载荷** `payloads/card-S9PRORES-4K.BIN` / `card-S9PRORES-FHD.BIN`。

### 安全模型

- **100% RAM-only**：不写 Flash、不写 eMMC、不写 EEPROM；断电即完全恢复原厂。
- 所有写操作前均先读回校验；安装后再次回读校验；提供双向无损卸载（`uninstall` / OFF）。
- 离线回归覆盖：派发器 112/112 指令反汇编、66/66 ProRes 目标档位、16/16 分流判别、
  S9C1 2/2、S9M1 7/7、`build_web --check` 10/10 数据包逐字节一致。

### 已知限制

- 本版本的分流派发器、向导与网页激活器已完成**全量离线协议与固件表验证**，
  尚待更多用户真机试拍确认。
- **纯原厂裸机「不接电脑、纯插卡冷开机自动生效」不可实现**：官方固件带整包 ECDSA P-256
  签名，且原生启动链与菜单服务均无扫卡执行入口。写 eMMC 引导属于高风险变砖操作，
  本项目不提供、不分发。
- ProRes RAW 受传感器 Bayer 层限制，本项目不含（见 `docs/` 相关分析）。

### 反馈

公测期请使用 [BUG 反馈模板](.github/ISSUE_TEMPLATE/bug_report.yml) 提交问题，
并附上 `python tools/verify_project.py` 的完整输出与相机固件版本（机身菜单可查）。
