# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [Unreleased]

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
