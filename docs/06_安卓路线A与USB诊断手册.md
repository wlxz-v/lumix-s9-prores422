# 06 · 路线 A：安卓原生 USB 直连 App（技术路线与 USB 诊断手册）

> 适用：**Panasonic LUMIX DC-S9（固件 0210）** ProRes 422 / ProRes 422 HQ 内录解锁。
> 目标：把「电脑 + Python 批处理」换成「手机插线即用」，并给出链路层排障依据。

---

## 一、路线 A 的定义与五条硬前提

路线 A = **手机作为 USB Host 直连相机**，一个 App 走完两个阶段：

| 阶段 | 相机枚举 | 传输方式 | App 动作 |
|---|---|---|---|
| 阶段 1 | 04DA:2370 服务模式（厂商接口 FF/A0/B0） | Bulk OUT/IN + 4 条 Vendor 控制传输 | 读机型 DSCD641、读 9340 现况、下发纯 RAM 的 9340=1 |
| 阶段 2 | 04DA:FFFE CDC-ACM 串口 | Bulk 串口 115200 8N1 | 注入 496 B 派发器 + 32 B 控制块 + Bank-7 4K 补丁 + 钩子，逐字节回读 |

**硬前提（真机失败几乎全部出在这里）：**

1. 手机 Type-C 口必须是 USB 3.x Host。只有 USB 2.0（480 Mbps）的机型在服务模式握手上会被相机拒绝。
2. 线材必须带 SuperSpeed 差分对。随手拿的 C-to-C 快充线约九成只有 USB 2.0 芯。
3. 必须先让相机进入服务模式，再插线。反序插入会枚举成 MTP/存储类，2370 永远不会出现。
4. 手机要处于 Host 角色。C-to-C 直连时 PD 协商可能把手机变成「给相机供电的从设备」，此时 UsbManager.deviceList 直接为空。
5. 国产 ROM（ColorOS / OriginOS / HyperOS）默认关闭「OTG 连接」，并会在闲置后自动关闭。

> 阶段 2（串口注入）不挑链路速率：只要手机能枚举到 04DA:FFFE，USB 2.0 手机也能完成注入与热切换。这就是路线 B 的入口。

---

## 二、分层架构（v0.2.0）

    MainActivity            状态机 + USB 权限 + 热插拔 + 运行日志
     ├─ UsbDiag             全量总线扫描 / 链路速率判定（只读，不需要权限）
     ├─ ServiceModeSession  阶段 1：04DA:2370 服务模式字节流（移植 tools/mlservice.py）
     └─ CdcAcmSerial        阶段 2：CDC-ACM 串口（移植 tools/mlconsole.py）
          └─ ProResConsole  dq / eq / install / mode / status / uninstall（移植 tools/mlprores.py）
               └─ S9Config  常量 + 496 B 派发器 qwords（由 tools/build_android.py 生成，sha256 锁定）

字节级一致性由两项校验守护：`python tools/build_android.py --check` 与 `python tools/verify_project.py` 第 8c 项。

---

## 三、v0.2.0 修复的五个真问题

1. **盲检改为全量诊断。** v0.1.0 只硬匹配 04DA:2370，没命中就一句「未发现设备」，无法区分「没枚举」「PID 不同」「降级到 USB 2.0」。现在启动即扫描，每个设备的 VID/PID、接口类、端点方向与 maxPacketSize 全部可见。
2. **USB 权限双保险。** Android 13/14 与部分 ROM 会吞掉 `UsbManager.requestPermission` 的广播（RECEIVER_NOT_EXPORTED 与系统发送方不匹配时尤其明显）。现在广播 + 每 300 ms 轮询 `hasPermission()`、20 s 超时，任一路成功即可继续。
3. **singleTop 与 onNewIntent。** 系统在 USB_DEVICE_ATTACHED 命中 device_filter.xml 时会自行授权并把设备交给当前页；缺 singleTop 就另起一个 Activity，权限与设备对象丢失。
4. **claimInterface 顺序。** v0.1.0 在占用接口前先发 SET_INTERFACE 控制传输。桌面端 mlservice.py 从不发这个请求，松下私有接口会因此 STALL。现在统一「先 claim（先不带 force，失败再 force），成功后才允许后续传输」。
5. **策略标签对齐。** Level 3/4/5 是菜单分流（split-422 / split-hq / split-dual），不是「固定 4K 档」。文案已与 tools/mlprores.py 的 LEVEL_NAMES 逐字对齐，避免误选后画面风格与预期不符。

---

## 四、链路判定表（照表读诊断结果）

| 诊断现象 | 含义 | 处置 |
|---|---|---|
| 列表 0 个设备 | 手机根本没枚举 | 开 OTG 开关 → 换「USB-A 母口 OTG 转接头 + 已验证数据线」→ 先在相机进服务模式再插线 |
| Bulk 端点 512 B | 降级 USB 2.0 HighSpeed | 阶段 1 大概率失败：换 USB 3.0 口/线，或改走路线 B |
| Bulk 端点 64 B | 降级 USB 1.1 FullSpeed | 同上，基本只能走路线 B |
| Bulk 端点 1024 B 且 2370 在列 | 真 SuperSpeed，可直连 | 点「探测设备 / 读取状态」 |
| 只有 04DA:FFFE | 相机已在串口模式 | 跳过阶段 1，直接「连接串口 / 核验身份」 |
| 有 Panasonic 其它 PID | 枚举成 MTP/存储类 | 相机没进服务模式，或进模式后没重新插线 |
| openDevice 返回 null | 权限未给 / 内核驱动占用 | 系统弹窗里授权；关闭 LUMIX Tether 与相册类 App；重新插拔 |

---

## 五、排障决策树（插上相机手机没反应）

    ① 点「扫描 USB 总线」，列表为空？
       ├─ 是 → 开 OTG 开关；换 OTG 转接头（不要 C-to-C 直连）；换数据线
       │        仍为空 → 手机 Type-C 口不支持 Host → 走路线 B / C
       └─ 否 → ② 列表里有 04DA:2370 吗？
                ├─ 有 → ③ maxPacketSize 是 1024 吗？
                │        ├─ 是 → 点「探测设备」，确认 modelId 为 DSCD641
                │        └─ 否 → 换 USB 3.0 线/口，或走路线 B
                └─ 没有 → ④ 是否只有 04DA:FFFE 或别的 Panasonic PID？
                         ├─ 只有 FFFE → 相机已进串口态，直接跑阶段 2
                         └─ 其它 PID → 相机未进服务模式（按键组合/开机顺序），或需重新插线

---

## 六、与桌面端的一致性

| 桌面端 | 安卓端 | 一致性依据 |
|---|---|---|
| tools/mlservice.py | ServiceModeSession.kt | 同一组 4 条 Vendor 控制传输，同一份 7 字节 modelId |
| tools/mlprores.py | ProResConsole.kt | 同一份 496 B 派发器 qwords、同一 CTL 布局（magic PRO2 / level / resMask） |
| tools/mlconsole.py | CdcAcmSerial.kt | 115200 8N1 + 同一 `dq <addr>` 行协议与正则 |
| tools/build_android.py | S9Config.kt | 自动生成常量，sha256 与派发器字节锁定 |

---

## 七、构建与产物

零 Gradle 手工流水线（aapt2 → javac → kotlinc → d8 → zipalign → apksigner）：

    bash android/scripts/build_apk.sh

| 版本 | 文件 | 大小 | sha256 |
|---|---|---|---|
| v0.1.0 | dist_android/S9-ProRes-Activator-0.1.0-debug.apk | 1 225 326 B | 4d4a06258ee2d514e6a320daef1de2c0337320288cb75ba6d6447fcc460e3b2a |
| v0.2.0 | dist_android/S9-ProRes-Activator-0.2.0-debug.apk | 1 233 518 B | b272c732e1f423cda753bdc540c3b3c0f4986e895657504861e123dcf0dd84e9 |

签名证书 CN=Android Debug（自签，仅供测试）；长期分发请换正式 keystore。

---

## 八、安全边界

App 只做 RAM 写入，不改分区、不写 eMMC、不触碰固件签名校验；发到手机的每一个字节都可回读、可卸载（Level 0 = 原厂 OFF），断电即恢复原状。这条边界与桌面端 100% 相同。