# LUMIX DC-S9 Apple ProRes 422 / 422 HQ 内录解锁（独立可复现项目）

> 适用机型：**Panasonic LUMIX DC-S9**（机型码 `MC8259`，固件严格锁定 **`0210` / V2.10**）  
> 核心特性：**100% RAM-only，零 Flash / eMMC 写入**；断电或卸载即瞬间恢复 100% 原厂固件。  
> 真机实测成果：已稳定内录 **FHD 24p/25p 422 (121–126M)**、**FHD 50p HQ (378M)**、**UHD 4K 25p 422 (553M)**、**C4K 25p 422 (541M)** 与 **C4K 25p HQ (811M, 15s 优雅成片)**。


> **公测版本 `v0.9.0-beta.3`** — 独立纯 RAM 开源实现，见 [CHANGELOG.md](CHANGELOG.md)。
> **路线声明**：本项目采用**完全独立的纯 RAM ARM64 分流派发器 + Bank-7 补丁技术路线**，**不依赖任何第三方激活器、不刷机、不写 eMMC**；纯原厂未激活的 DC-S9（FW 0210）直接按下方「路径 A」或「路径 B」即可使用。
> 许可：[MIT](LICENSE)（第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）。
> 遇到问题请按 [BUG 反馈模板](.github/ISSUE_TEMPLATE/bug_report.yml) 提交，并附上 `python tools/verify_project.py` 的完整输出。

---

## 一、核心原理一句话

DC-S9 搭载的 Socionext SC2006B 片内 **ProRes 硬件 ASIC、完整驱动与 95 条固件模式表记录全部完好**，但官方做过两层软限制：
1. **菜单裁剪**：`MC8259_allmenu.xml` 的 111 档画质里 ProRes = 0 条；
2. **4K 内存门禁**：ProRes 内存布局 `Preset4`（`0x11F0ED7FC`）将非 FHD/2K 导向 DC-S9 不存在的 **3 GB Bank `0x41`** 导致 OOM 自动热重启。

本项目通过在运行期 RAM 中注入一个 **496 字节 ARM64 智能分流派发器**（挂钩实体按键调用点 `0x11C774A24`，控制块 `0x11E5AA600`）+ **1 条 4 字节 Bank-7 补丁**（`0x11F0ED7FC: csel → nop`），即可让相机实现**原生菜单自由选录原厂 MOV 或 Apple ProRes 422 / 422 HQ**（FourCC `apcn` / `apch`，`yuv422p10le`，24-bit `pcm_s24be` + `tmcd`）：

| 相机原生录制质量菜单 | 默认分流模式 (`split-422` / `split-hq`) | 双轨模式 (`split-dual`) |
|---|---|---|
| **`MOV 422/10-L`**（FHD / 4K / C4K） | **Apple ProRes 422 / 422 HQ**（自动匹配分辨率与帧率） | **Apple ProRes 422 HQ** |
| **`MOV 420/10-L`**（FHD / 4K / C4K） | **100% 原厂 HEVC MOV**（不拦截） | **Apple ProRes 422** |
| **`MP4` / `MP4 Lite` / 代理 / 120p VFR** | **100% 原厂编码**（永不拦截） | **100% 原厂编码** |

> 💡 **拔线机内秒切技巧**：把相机 `MOV 420/10-L` 存到机顶 **`C1`**，把 `MOV 422/10-L` 存到 **`C2`**。解锁完成后直接拔掉 USB 线，拨动 `C1 / C2` 转盘即可在「原厂 MOV」与「Apple ProRes 422 / HQ」之间 0.5 秒自由切换！

---

## 二、快速开始（纯原厂裸机双工具 + SD 卡分发三路径）

### 路径 A（最推荐 · 纯原厂未激活裸机）：Windows 双击一键解锁向导

> 适合 100% 原厂未激活的 DC-S9 (FW 0210)；纯 Python 3 标准库 + Windows WinUSB/Win32 ctypes，零第三方依赖。

1. 双击根目录 [`一键启动_ProRes解锁向导.bat`](一键启动_ProRes解锁向导.bat)（或命令行执行 `python tools/quick_unlock.py`）。
2. 向导自动识别服务模式 (`04DA:2370`) → 一键只读校验并置位纯 RAM `9340=1` → 提示保持开机拔插一次 USB 线并自动捕获 `COMx` → 核验 `DC-S9 / 0210`。
3. 交互选择模式策略（推荐 **`[1] 菜单分流 ProRes 422`** 或 **`[2] 菜单分流 ProRes 422 HQ`**），自动写入派发器 + 4K Bank-7 补丁并逐字节回读校验。
4. 拔掉 USB 线即可使用相机原生菜单自由选择录制原厂 MOV 或 ProRes；保持开机即可持续生效，关机自动 100% 恢复原厂。

### 路径 B（最推荐 · 跨平台图形界面）：离线网页激活器（桌面 + 安卓 Chrome 全流程）

> 单个自包含 HTML 文件 [`web/index.html`](web/index.html)，零外部 CDN、100% 离线，内置与 `mlprores.py` 逐字节一致的派发器（由 `tools/build_web.py` 自动生成并校验）。支持 **Windows / macOS / Linux / Android（Chrome / Edge）**——桌面端第 2 步走 WebSerial，**安卓端自动启用纯 JS 内置 WebUSB CDC-ACM 串口驱动（`04DA:FFFE`）**，免装手机 App 即可在浏览器内完成两阶段全流程。

1. **Windows 推荐（免 Zadig 驱动替换）**：直接双击根目录 [`启动网页激活器.bat`](启动网页激活器.bat)（通过 [`tools/web_server.py`](tools/web_server.py) 启动 `http://localhost:8765/` 本机 WinUSB 桥接服务并自动打开 Chrome/Edge）。
   - *为什么推荐本地启动？* Windows 10/11 自带 `winusb.inf` 会自动驱动 `04DA:2370` 但不写 `DeviceInterfaceGUIDs`，因此纯浏览器 WebUSB 会显示「无兼容设备」，而本地桥接直接复用本机 WinUSB 通道，**免装 Zadig 即可一键完成第 1 步**，随后第 2 步直连 WebSerial（`COMx`）！
2. **Android / macOS / Linux 在线版**：使用 **Chrome / Edge** 直接访问 **<https://wlxz-v.github.io/lumix-s9-prores422/>**（Android 需打开系统 OTG 开关并配合 USB 3.0 线/OTG 转接头；macOS / Linux 免驱直连；Windows 用在线版第 1 步需先用 Zadig 为 `04DA:2370` 写入 WinUSB 接口 GUID，或先通过路径 A/本地桥接开启串口后直接进第 2 步）。
3. **操作流程**：第 1 步「只读校验 → 写入 RAM `9340=1`」→ 保持相机开机拔插 USB 线 → 第 2 步「连接相机串口」（桌面自动走 WebSerial，安卓自动走 WebUSB CDC-ACM）→ 勾选「菜单分流 · ProRes 422 / HQ」→「一键安装并校验 ProRes」。
   *(注：仅 iOS / Safari / Firefox 受浏览器限制不支持 WebUSB/WebSerial。)*

### 路径 C（SD 卡 Q 键菜单分发）：拷入 SD 卡，Q 键菜单增加 `PRORES 422 HQ` 模块

> 适用于已具备 Q 键菜单引导（`S9QL45` `S9M1` 框架）的 DC-S9 机身；**100% RAM-only，不改任何第三方程序，不绕过许可位**。

1. 将 [`dist_sd_card/S9MENU2.BIN`](dist_sd_card/S9MENU2.BIN)（4,160 B，FNV `0xD4168D19`）直接复制到 SD 卡根目录（复用免费槽位 2；详细说明见 [`dist_sd_card/README_拷卡说明.txt`](dist_sd_card/README_拷卡说明.txt)）。
2. 插卡开机，按机背 **Q 键**打开扩展菜单，菜单中自动出现 **`PRORES 422 HQ`** 功能模块。
3. 选中按 **SET** 即可在机内循环切换：**第 1 次 → 菜单分流 ProRes 422 (`MOV 422/10-L` 录 422，`MOV 420` 留原厂) → 第 2 次 → 菜单分流 ProRes 422 HQ → 第 3 次 → OFF（原厂透传）**。
4. 如需固定单模式或全局模式，可使用 [`dist_sd_card/optional_fixed_modes/`](dist_sd_card/optional_fixed_modes/) 下的 5 个变体，或用 `tools/mlmenu_prores.py build` 自定义。

### 路径 D（手机 / 平板）：Android USB-OTG 独立 App

> 面向没有电脑、只有安卓手机的场景。用 **USB-OTG** 直连相机，把服务模式置位（`9340=1`）与串口注入两步全部在手机上完成，**纯 RAM、零 Zadig、零 WebSerial**。

1. 直接装预构建包 `dist_android/S9-ProRes-Activator-0.2.0-debug.apk`（1 233 518 B，sha256 `b272c732…f0dd84e9`）；要自己构建就走 `bash android/scripts/build_apk.sh`（零 Gradle）。详见 [android/README.md](android/README.md) 与 [docs/06_安卓路线A与USB诊断手册.md](docs/06_安卓路线A与USB诊断手册.md)。
2. **先看 App 里的「USB 总线诊断」**：列表为空说明手机没枚举（查 OTG 开关、别用 C-to-C 直连、换带 SuperSpeed 的线）；Bulk 包长 512 B 说明降级到 USB 2.0，阶段 1 大概率失败。
3. 相机进 **服务模式** → OTG 连接手机 → App 内「探测设备」→「开启 9340=1」。
4. 保持相机开机拔插 USB 线并切到 **串口 / CDC 模式** → App 内「连接串口 / 核验身份」→ 选策略 →「一键安装并校验」。
5. 拔线即可在相机原生菜单自由录 MOV / ProRes；支持「热切换策略」「查看状态」「还原原厂」。

### 进阶 CLI（Windows 命令行手动操作）

```powershell
cd <解压后的项目目录>

# 0) 离线完整性自检（含派发器反汇编、S9C1/S9M1 复现、向导与网页字节码同步校验）
python tools/verify_project.py

# 1) 服务模式开启 RAM 串口
python tools/mlservice.py probe
python tools/mlservice.py enable-console --confirm
# -> 保持相机开机，仅拔插一次 USB 线，相机将枚举为 COMx

# 2) 一键安装（推荐菜单分流模式 split-422 / split-hq，或全局 422 / hq）
python tools/mlprores.py install --level split-422 --port COM3

# 3) 随时热切换 / 查看遥测 / 双向卸载
python tools/mlprores.py mode split-hq --port COM3             # 热切换为分流 ProRes 422 HQ
python tools/mlprores.py mode off --port COM3                  # 临时关闭回原厂 MOV
python tools/mlprores.py status --port COM3                    # 查看映射遥测与补丁状态
python tools/mlprores.py uninstall --port COM3                 # 恢复原厂指令（或直接关机）
```

如需控制台/自启动 S9C1 SD 卡载荷，直接使用已验证的 [`payloads/card-S9PRORES-4K.BIN`](payloads/card-S9PRORES-4K.BIN)（908 B，FNV `0xB241BC7B`），详见 [操作指南](docs/02_完整操作指南.md)。

---

## 三、文档导航（建议按顺序阅读）

| 文档 | 内容摘要 |
|---|---|
| [docs/01_技术原理与实现架构.md](docs/01_技术原理与实现架构.md) | 硬件 ASIC/驱动证据链、挂钩点 `0x11C774A24`、661×60 B 模式表解码、ARM64 派发器、`Preset4` `0x11F0ED7FC` Bank-7 单指令补丁、S9C1 容器与安全模型 |
| [docs/02_完整操作指南.md](docs/02_完整操作指南.md) | USB 联机热注入 + SD 卡 S9C1 载荷双路径、相机菜单↔ProRes 对照表、热切换/遥测/卸载、SD 卡速与时长估算、`ffprobe` 验片、应急恢复 |
| [docs/03_前期测试全过程与问题解决方案.md](docs/03_前期测试全过程与问题解决方案.md) | 从固件解包、菜单否证、偏移 `0x1CD4CA0` 勘误、FHD 首录、P2 2×2 实验（含 `0x407` 跨制式黑屏事故与 `mlbootprobe` 定位 `0x11C87EF50` 空桩）、P3 4K/C4K 三连解锁全记录与 10 大避坑解法 |
| [docs/04_原始文件对照与校验台账.md](docs/04_原始文件对照与校验台账.md) | L0 官方固件 `S9___V21.bin`、5 轮 AES 解包与 LZ4 解压、L1 分区与 6 处关键原厂机器码锚点、L2 载荷哈希与独立模块总览 |
| [docs/05_后续路线图与长效方案评估.md](docs/05_后续路线图与长效方案评估.md) | 长效注入（关机不丢失）四条路线评估：Android OTG App / Type-C 硬件激活棒（零变砖）/ eMMC 持久化引导（高风险的 4 道红线）/ EEPROM 否决理由，以及新固件与 NTSC 扩展计划 |
| [docs/06_安卓路线A与USB诊断手册.md](docs/06_安卓路线A与USB诊断手册.md) | 路线 A（手机 USB Host 直连相机）：五条硬前提、App 分层架构、v0.2.0 修的五个真问题、链路判定表（1024/512/64 B 包长含义）、真机排障决策树、构建与产物 |
| [android/README.md](android/README.md) | **安卓 USB-OTG 独立 App**：构建方式、两阶段（服务模式置位 + 串口注入）使用流程、录制策略与安全边界、故障排查 |

---

## 四、目录结构

```text
lumix-s9-prores422/
├── README.md                              # 本说明
├── 一键启动_ProRes解锁向导.bat              # 【推荐·裸机】Windows 双击一键交互式解锁向导
├── 启动网页激活器.bat                       # 【推荐·图形界面】本地启动 http://localhost:8765/（本机 WinUSB 桥接免 Zadig）
├── requirements.txt                       # 依赖说明（运行期零外部依赖；离线反汇编需 capstone）
├── .gitignore
├── web/
│   └── index.html                         # 单文件离线网页激活器（支持本机 WinUSB 桥接 / WebUSB + WebSerial）
├── docs/                                  # 5 份完整技术文档（原理 / 操作 / 测试与排障 / 原始件对照 / 长效路线图）
├── tools/                                 # 独立 Python 工具链
│   ├── quick_unlock.py                    # 【核心】纯原厂裸机交互式一键向导（服务模式 -> 串口 -> 菜单分流安装）
│   ├── web_server.py                      # 【核心】本机 127.0.0.1 网页激活器静态服务 + WinUSB 桥接（免 Zadig）
│   ├── mlwindrv.py                        # Windows USB 驱动与 DeviceInterfaceGUIDs 诊断器
│   ├── build_web.py                       # 网页激活器自动同步生成器与字节码校验器
│   ├── build_android.py                   # 安卓 App 常量生成器（从 mlprores.py 生成 S9Config.kt 并校验 sha）
│   ├── mlusb.py                           # USB 3 枚举检查（VID 0x04DA / PID 0x2370）
│   ├── mlservice.py                       # 纯 WinUSB 临时置位 RAM 9340=1（零 EEPROM 写入）
│   ├── mlconsole.py                       # Windows 原生 Win32 串口控制台客户端
│   ├── mlprores.py                        # 【核心】ProRes 422/HQ 智能分流派发器 + 4K 补丁 + S9C1 生成器
│   ├── mlmenu_prores.py                   # 【核心】S9M1 Q 键菜单插件生成器（产出可直接拷卡的 S9MENU2.BIN）
│   ├── mlprores4k.py                      # 独立 4K/C4K Bank-7 补丁与实时内存池诊断探针
│   ├── mlbootprobe.py                     # ProResCodec_Activate (0x11EE73AA8) 启动返回码探针
│   ├── mlbin.py / s9pack.py               # S9C1/S9M1 容器构建、解析、FNV-1a32 校验与回环自检
│   ├── dump_modes.py                      # 离线 661×60 B 录制模式表普查工具
│   ├── verify_project.py                  # 一键全项目离线校验器（含派发器、向导、网页同步、S9M1/S9C1、原厂锚点）
│   └── unpack/                            # 官方 UPD 5 轮 AES 解包器 (Node ESM) + LZ4 解压脚本
├── android/                               # 【手机端】USB-OTG 独立 App（Kotlin，S9Config.kt 由 tools/build_android.py 生成）
│   ├── README.md                          # 构建与两阶段使用说明
│   ├── tools/build_android.py → ../tools/build_android.py  # 派发器/锚点常量生成器（在仓库根 tools/ 下）
│   └── app/src/main/java/com/iriscode/s9prores/  # USB/串口/派发器注入实现
├── dist_sd_card/                          # 【分发包】可直接拷入 SD 卡根目录的 Q 键菜单插件包
│   ├── S9MENU2.BIN                        # 默认分流循环版：PRORES 422 HQ（Split 422 -> Split HQ -> OFF）
│   ├── README_拷卡说明.txt                 # 终端用户三步拷卡说明
│   └── optional_fixed_modes/              # 可选固定单模式（SPLIT-422 / SPLIT-HQ / 422-ONLY / HQ-ONLY / OFF）
├── payloads/                              # 预编译 S9M1 & S9C1 载荷（100% 源码逐字节可复现）
│   ├── S9MENU2.BIN                        # 【推荐】S9M1 Q 键菜单插件 (4,160 B, FNV 0xD4168D19)
│   ├── card-S9PRORES-4K.BIN               # S9C1 控制台/自启动载荷：FHD + UHD 4K + C4K + Bank-7 (908 B, FNV 0xB241BC7B)
│   └── card-S9PRORES-FHD.BIN              # S9C1 仅 FHD 保守版 (868 B, FNV 0x5A7E505B)
├── data/
│   ├── prores_modes_table.csv             # 固件模式表全部 95 条 ProRes 422 / 422 HQ 档位明细
│   └── originals_manifest.json            # L0/L1/L2 哈希与 6 处原厂机器码锚点机器可读台账
└── firmware/                              # 放置用户自行解包的原厂固件分区以供离线交叉校验
```

---

## 五、安全铁律（严禁违背）

1. **固件版本必须为 `0210`（V2.10）**，非此版本立即停手。
2. **绝不读取未确认上电的 MMIO**（如 `0x17150000`），否则串口任务挂死需扣电池恢复。
3. **不跨画幅（`res_id`）、不跨制式（PAL/NTSC）强行 `--force`**；使用默认智能派发器自动匹配即可。
4. **机身回放提示「无法回放」属原厂限制**，插卡至电脑即可正常播放与剪辑；如遇任何异常，扣电池 10 秒即可 100% 恢复原厂。

---

## 六、版本、许可与公测反馈

**当前版本**：`v0.9.0-beta.3`（Public Beta）

本仓库以 [MIT License](LICENSE) 发布。随附的第三方组件（官方固件解包工具 `open-camera-firmware` by **iampaulc**，MIT）保留其原始版权声明，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目与 Panasonic Corporation 无任何隶属关系，不包含、不再分发任何厂商固件镜像。

**公测期请重点反馈以下场景**（这些正是离线验证覆盖不到的部分）：

| 待验证场景 | 如何反馈 |
|---|---|
| FHD 25p `MOV 422/10-L` → ProRes 422 能否正常录制成片 | 提交成片 `ffprobe` 输出（`codec_tag_string` 应为 `apcn`，`pix_fmt` 为 `yuv422p10le`） |
| 4K / C4K 25p 在 Bank-7 补丁下是否稳定、有无热重启 | 录制时长 + 是否出现「自动重启」/ 黑屏 |
| `MP4` / `MP4 Lite` / 代理 / 120p 是否被误拦截 | 说明具体档位与现象 |
| Q 键菜单 `PRORES 422 HQ` 是否出现、循环切换是否正常 | 机身屏幕截图或录像 |
| 卸载（`uninstall` / OFF）后是否 100% 回到原厂 | `mlprores.py status` 输出 |

**回退方式（任何异常都适用）**：关机 → 扣电池 10 秒 → 装回开机。因为全部改动只存在于 RAM，断电即彻底消失。

**复现门槛**：Python 3.9+（运行期零第三方依赖）；仅离线反汇编自检需 `capstone>=5.0.0`；解包官方固件需 Node.js 18+。详见 [requirements.txt](requirements.txt)。

---

## 七、后续路线图与长效方案选项（Roadmap）

> 详细评估见 [docs/05_后续路线图与长效方案评估.md](docs/05_后续路线图与长效方案评估.md)。本节是给开发者的速览。

**当前基线是 100% RAM-only**：4 处改动（496 B 派发器 + 32 B 控制块 + 挂钩 `0x11C774A24` + Bank-7 补丁 `0x11F0ED7F8`）全部只写易失性 RAM，**0 字节写入 Flash / eMMC / EEPROM**。因此关机 / 换电池即回归原厂——这是缺点，更是**物理级 0 变砖**的安全底线。

想把「长效 / 关机不丢失」做出来，只有四条路线，横向对比如下：

| 路线 | 原理 | 写机内存储 | 变砖风险 | 进公测 | 建议 |
|---|---|---|---|---|---|
| **R1 · Android OTG App** | 手机 USB Host 直接接管 `04DA:2370`(WinUSB 等价) + `04DA:FFFE`(CDC-ACM) | 否 | **0** | 可（独立发布） | ⭐ 首选，补齐手机无 WebSerial + 出门不带电脑 |
| **R2 · Type-C 迷你激活棒** | 树莓派 Zero 2W / aarch64 Linux SBC 跑 libusb，插上自动注入 | 否 | **0** | 可（硬件开源） | ⭐ 次选，脱机零依赖、换机通用 |
| **R3 · eMMC 持久化引导** | 机内未校验可写区植入极简加载器，开机自动打 RAM 补丁 | **是** | **高** | **严禁** | ⚠️ 仅自用研究，必须过 4 道生死红线 |
| **R4 · EEPROM 固化 `9340`** | 把串口开关写进 EEPROM | **是** | 中 | **严禁** | ❌ 否决：只开串口、不能自动注入，还破坏日常 MTP 识别 |

**给贡献者的起点**：想手机/脱机激活 → 移植 `tools/mlservice.py` + `tools/mlprores.py` 到 Android USB Host 或 libusb，**协议字节保持不变**；想支持新固件 / NTSC → 把 6 处锚点做成「按固件指纹自动搜索」的定位器并扩展 `data/prores_modes_table.csv`。

**底线不变**：公测 `main` 永远 100% RAM-only；eMMC 路线只可能存在于作者自用研究分支，绝不并入发行版（写 eMMC 时掉电 / 版本不符 / 误操作都可能**不可逆变砖**，扣电池无法恢复）。
