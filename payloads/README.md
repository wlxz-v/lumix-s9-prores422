# payloads/ — 预编译 SD 卡载荷（S9M1 Q 键菜单插件 & S9C1 容器）

本目录包含经源码逐字节复现与 FNV-1a32 校验的预编译载荷，**全部 100% RAM-only**，静态派发器统一落点 `0x11E5AAB00`（自动避让 `fw21-loader.bin` 所占用的 `0x11E5AA400..AAA80`，且在 `S9QL45` 卸载插件内存池后依然常驻运行）。

## 一、S9M1 Q 键菜单插件（推荐用于分发）

| 文件 | 菜单标题 | 模式 | 大小 | Payload | FNV-1a32 | 说明 |
|---|---|---|---:|---:|---|---|
| `payloads/S9MENU2.BIN`（同步于 `dist_sd_card/S9MENU2.BIN`） | `PRORES 422 HQ` | `cycle` | `4,160 B` | `4,096 B` | `0x9EBA5DA0` | **分发首选**：拷进卡根按 Q 键直接出现菜单项；每次点击循环切换 `422 → HQ → OFF`（含 FHD+4K+C4K 与 Bank-7 补丁） |
| `dist_sd_card/optional_fixed_modes/S9MENU2-422-ONLY.BIN` | `PRORES 422` | `422` | `4,160 B` | `4,096 B` | `0xF7BE11E5` | 每次点击固定开启 ProRes 422 |
| `dist_sd_card/optional_fixed_modes/S9MENU2-HQ-ONLY.BIN` | `PRORES 422 HQ` | `hq` | `4,160 B` | `4,096 B` | `0x95DEB325` | 每次点击固定开启 ProRes 422 HQ |
| `dist_sd_card/optional_fixed_modes/S9MENU2-OFF.BIN` | `PRORES OFF` | `off` | `4,160 B` | `4,096 B` | `0x07595E86` | 专用关闭插件：同时还原 `0x11C774A20` 与 `0x11F0ED7F8` 原厂指令 |

从源码重建与校验：
```powershell
python tools/mlmenu_prores.py selftest
python tools/mlmenu_prores.py build --mode cycle --name "PRORES 422 HQ" --out payloads/S9MENU2.BIN
python tools/mlmenu_prores.py inspect payloads/S9MENU2.BIN
```

## 二、S9C1 控制台 / 自启动载荷

| 文件 | 大小 | Payload | FNV-1a32 | 默认级别 | `res_mask` | 含 4K Bank-7 补丁 | 说明 |
|---|---:|---:|---|---|---|---|---|
| `card-S9PRORES-4K.BIN` | `736 B` | `720 B` | `0x1C7F672C` | `1` (422) | `0x00001880` (FHD+4K+C4K) | **是** (`0x11F0ED7FC -> nop`) | 串口 `sx` / `S9AUTO` 通道首选 |
| `card-S9PRORES-FHD.BIN` | `696 B` | `680 B` | `0xD82E1FC5` | `1` (422) | `0x00001000` (仅 FHD) | 否 | 极简保守版（仅录 FHD） |

从源码重建与校验：
```powershell
python tools/s9pack.py inspect payloads/card-S9PRORES-4K.BIN payloads/card-S9PRORES-FHD.BIN
python tools/mlprores.py build-s9c1 --level 422 --out payloads/card-S9PRORES-4K.BIN
python tools/mlprores.py build-s9c1 --level 422 --res-mask 0x1000 --no-4k-patch --out payloads/card-S9PRORES-FHD.BIN
```
