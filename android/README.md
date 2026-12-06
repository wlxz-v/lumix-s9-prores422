# S9 ProRes 激活器 · Android 版（USB OTG 独立 App）

> 面向 **Panasonic LUMIX DC-S9（固件 0210）** 的 **纯 RAM** ProRes 422 / 422 HQ 内录解锁器，
> 把桌面端的 Python + 网页两条通路完整搬到 **安卓手机 / 平板** 上，用 **USB-OTG** 直连相机完成注入。
> 与桌面版共用同一套派发器、锚点与校验逻辑（由 `tools/build_android.py` 从 `tools/mlprores.py` 自动生成 `S9Config.kt`，逐字节一致）。

---

## 一、它做什么

DC-S9 的 ProRes 硬件与固件模式表完好，只被两层软限制锁住（菜单裁剪 + 4K 内存门禁）。
本 App 通过两步完成解锁，全部只写相机 **RAM**，**不碰 eMMC / Flash**，关机或卸载后 100% 恢复原厂：

1. **阶段 1 · 服务模式（`04DA:2370`）**：只读校验机型后，下发纯 RAM 指令 `9340=1`，
   让相机重新枚举出串口控制台（`04DA:FFFE`，CDC-ACM 115200 8N1）。
2. **阶段 2 · 串口注入（`04DA:FFFE`）**：向相机控制台逐条写入 **496 字节 ARM64 智能派发器**
   与 **32 字节控制块**、按需写入 **1 条 Bank-7 4K 补丁**，并挂接录制入口钩子；每一步都 **逐字节回读校验**。

> 手机端无需 Zadig、无需 WebSerial，直接用安卓 USB Host 打开相机的厂商接口与 CDC 串口。

---

## 二、环境与权限

- 安卓 **5.0（API 21）及以上**，设备需支持 **USB Host（OTG）**（绝大多数现代安卓手机/平板都支持）。
- 一根 **支持数据传输的 USB-C / OTG 线**（很多充电线只供电、不传数据，会表现为「未发现设备」）。
- 首次连接相机会弹出系统 **USB 权限** 对话框，请点「允许」；建议勾选「默认用于该设备」。

---

## 三、构建

### 方式 A：Android Studio（推荐）

1. Android Studio 打开本目录 `android/`（Gradle 工程，AGP 8.5.2 / Kotlin 1.9.24 / Gradle 8.7）。
2. 首次同步会自动下载 Gradle 与依赖。
3. 连接手机或启动模拟器（模拟器无真实 USB，需真机），点 **Run ▶**。

### 方式 B：命令行 Gradle

```bash
cd android
# 若本机没有 gradle wrapper jar，先生成（需要本机已装 Gradle 8.7+）
gradle wrapper --gradle-version 8.7
./gradlew :app:assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

> 需要本机具备 **JDK 17** 与 **Android SDK（compileSdk 35 / buildTools 34.0.0）**。仓库不附带 SDK。

### 方式 C：零 Gradle 手工构建（本机已验证，产物在 dist_android/）

本仓库的 APK 就是**不依赖 Gradle** 打出来的：本机 Gradle 在 Windows 上无法加载 `native-platform.dll`
（`Could not initialize native services`），因此改走 aapt2 → javac → kotlinc → d8 → zipalign → apksigner 的直连流水线。

```bash
# 前置：JDK17、Android SDK(build-tools/34.0.0 + platforms/android-35)、Gradle cache 里的 kotlin 编译器
bash android/scripts/build_apk.sh
# 产物：android/.build-apk/out/app-debug.apk（已 v1+v2+v3 签名，可直接安装）
```

脚本 9 步：① 从 Gradle 缓存暂存 kotlin-compiler-embeddable / stdlib / script-runtime / coroutines / trove4j / annotations
→ ② `aapt2 compile` 资源 → ③ 注入 `package="com.iriscode.s9prores"` 生成 Manifest（源 manifest 无该属性）
→ ④ `aapt2 link` 出未签名 APK + R.java → ⑤ `javac` 编 R.java → ⑥ `K2JVMCompiler` 编 Kotlin（`-classpath\ "$B/lib/*"` 必须通配）
→ ⑦ `d8 --debug` 出 classes.dex → ⑧ 注入 dex + `zipalign -p 4` → ⑨ `apksigner` 用本地 debug keystore 签名。

**预构建产物**：`dist_android/S9-ProRes-Activator-0.2.0-debug.apk`（1 233 518 B，sha256 `b272c732e1f423cda753bdc540c3b3c0f4986e895657504861e123dcf0dd84e9`），
`adb install -r` 即可装；签名证书为 `CN=Android Debug`（自签，仅测试用，上架需换正式 keystore）。

**v0.2.0 路线 A 强化（真机读不到相机时先看这里）**：
- 新增「USB 总线诊断」卡片：一键扫描全部 USB 设备，列 VID/PID、接口类、端点方向与 maxPacketSize，并直接判定链路速率（1024 B/包 = USB 3.x SuperSpeed 可用；512 B = 降级 2.0，阶段 1 大概率失败，改走路线 B）。
- 修复 UsbManager.requestPermission 广播被 ROM 吞掉的问题：广播 + 每 300 ms 轮询 hasPermission()，20 s 超时。
- launchMode=singleTop + onNewIntent：插线自动授权后不再丢设备对象。
- claimInterface 移到 SET_INTERFACE 之前（桌面端 tools/mlservice.py 从不发该控制传输，松下私有接口会 STALL）。
- Level 3/4/5 文案改为与 tools/mlprores.py 的 LEVEL_NAMES 逐字对齐（它们是菜单分流，不是固定 4K 档）。

**签名 keystore 已固定**：脚本第 25 行的 rm -rf 构建目录会清掉旧 keystore，历史上导致每次构建重新生成证书、升级安装报 INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match。现 keystore 固定在 android/keystore/debug.keystore，跨构建复用，正常升级 adb install -r 即可，无需先卸载。

**必须把 kotlin-stdlib 一起 dex 化**：编译用 `-no-stdlib` + classpath 引用，若 d8 只吃 `$B/classes`，
安装后一启动就 `ClassNotFoundException: kotlin.jvm.internal.Intrinsics`（`null` 检查注入的 Intrinsics 类不在 dex 里）。
脚本第 ⑦ 步已把 `kotlin-stdlib-2.0.20.jar` 与 `kotlinx-coroutines-core-jvm-1.9.0.jar` 一起作为 d8 输入，
产物 dex 3.5 MB → APK 1.2 MB，运行期零外部依赖。

**已验证**：q32g（Android 12 / x86_64）模拟器 `adb install` → 启动 → 界面完整渲染、无崩溃；
模拟器无 USB Host，故界面显示「USB Host 支持：否（本机不可用）」属预期，真机才走 OTG 流程。

---

## 四、使用流程

1. 在相机上进入 **服务模式**（按住指定按键组合开机，具体组合见相机维修手册 / 桌面版说明），
   用 OTG 线连接手机。
2. 打开 App → 点 **「探测设备 / 读取状态」**：确认机型为 `DSCD641`、当前 `9340` 值。
3. 点 **「开启 9340=1」**：App 只读校验机型与 EEPROM 保存区后下发纯 RAM 指令，回读逐字节确认。
4. 保持相机开机，**拔插一次 USB 线**，并在相机菜单中切换到 **串口 / CDC 模式**，
   让相机重新枚举为 `04DA:FFFE`。
5. 回到 App 点 **「连接串口 / 核验身份」**：校验 `version` 含 `DC-S9` 与 `0210`。
6. 选择 **录制策略**（默认 Level 3 · 4K/C4K ProRes HQ），按需勾选「同时写入 4K Bank-7 补丁」，
   点 **「一键安装并校验」**：写入派发器 + 控制块 + 4K 补丁 + 钩子，全部回读校验。
7. 看到「全部安装并回读校验通过」后，**拔掉 USB 线**，即可在相机原生菜单自由选择录 MOV 或 ProRes。
   保持开机即持续生效；关机自动恢复原厂。

**热切换**：保持串口连接时，可改选策略后点「热切换策略」即时生效，无需重装。
**还原**：点「还原原厂」可把钩子与 4K 补丁写回原厂指令（同样适用于关机重启后的干净状态检查）。
**状态**：随时点「查看状态」读取当前 Hook / 4K / Level / 遥测计数。

---

## 五、录制策略（Level）

| Level | 说明 | res_mask |
|---|---|---|
| **3** | 4K / C4K ProRes HQ（推荐） | `0x1880` |
| 4 | 4K ProRes 422 HQ（较轻） | `0x1880` |
| 5 | 4K ProRes 422（最轻） | `0x1880` |
| 1 | FHD ProRes HQ | `0x1880` |
| 2 | FHD ProRes 422 | `0x1880` |
| 0 | 原厂默认（不注入分流） | `0x1880` |

具体每档对应的机内菜单映射与桌面版完全一致，详见项目根目录 [README](../README.md) 与 `docs/`。

---

## 六、安全边界

- **纯 RAM-only**：不写 eMMC / Flash；关机或卸载后相机回到 100% 原厂固件。
- 每步写入后 **逐字节回读校验**；任一步不一致立即抛错中止，绝不「盲写」。
- 机型 / 固件 / EEPROM 保存区任一不符即拒绝执行（防止误伤其它机型或已持久化机身）。
- 4K 补丁仅当目标地址为 **原厂值** 时才改写；已是补丁值则跳过；出现异常值则安全中止。

---

## 七、目录结构

```
android/
├─ settings.gradle.kts / build.gradle.kts / gradle.properties
├─ gradle/wrapper/gradle-wrapper.properties
└─ app/
   ├─ build.gradle.kts / proguard-rules.pro
   └─ src/main/
      ├─ AndroidManifest.xml              # USB_DEVICE_ATTACHED 过滤（VID 04DA / PID 2370·FFFE）
      ├─ res/xml/device_filter.xml
      ├─ res/layout/activity_main.xml
      ├─ res/values/{strings,colors,themes}.xml
      ├─ res/drawable/ic_launcher.xml
      └─ java/com/iriscode/s9prores/
         ├─ S9Config.kt                   # 自动生成（勿手改），常量 + 派发器 qwords
         ├─ HexUtil.kt                    # 小端 / hex 工具
         ├─ ServicePackets.kt             # 阶段1 服务模式数据包
         ├─ ServiceModeSession.kt         # 阶段1 USB 厂商接口会话 + 9340 置位
         ├─ CdcAcmSerial.kt               # 阶段2 CDC-ACM 串口（无需第三方库）
         ├─ ProResConsole.kt              # 阶段2 dq/eq/install/mode/status/uninstall
         └─ MainActivity.kt               # UI + USB 权限 + 后台线程编排
```

---

## 八、重新生成 `S9Config.kt`

派发器字节或固件锚点如需变更，**只改** `tools/mlprores.py`，然后在仓库根目录执行：

```bash
python tools/build_android.py          # 重新生成 android/.../S9Config.kt
python tools/build_android.py --check  # 校验是否与 mlprores.py 逐字节同步
```

生成器会断言派发器 sha256 与 `mlprores.py` 完全一致（`7fcdefce3d195665…`），防止手改漂移。

---

## 九、故障排查

- **「未发现服务模式设备 04DA:2370」**：确认相机确实进入服务模式；换一根 **数据线**；确认手机支持 OTG（部分机型需在系统设置里开启 OTG）；用 App 里「探测设备」看是否枚举到。
- **「未发现串口设备 04DA:FFFE」**：说明阶段 1 未成功或相机还没切到串口/CDC 模式；先完成阶段 1 的「开启 9340=1」，再保持开机拔插线并切模式。
- **权限弹窗不出现**：部分 ROM 会静默拒绝，去「设置 → 应用 → 权限 / USB」手动允许，或重新插拔线。
- **写入回读不一致**：多为线材接触不良或相机在写入过程中被其它程序（如 LUMIX Tether）占用；关闭占用程序、换线重试。

---

本项目与桌面版共用同一技术路线：**独立的纯 RAM ARM64 分流派发器 + Bank-7 补丁**，不依赖、也不兼容任何第三方激活器。
