# 第三方组件与许可（THIRD PARTY NOTICES）

本项目自身的代码以 [MIT License](LICENSE) 发布。以下第三方组件按各自许可随附分发，
其原始版权声明保留在对应目录中。

---

## 1. open-camera-firmware / lumix-upd-toolkit

- **位置**：[`tools/unpack/lumix-upd-toolkit/`](tools/unpack/lumix-upd-toolkit/)
- **作者**：iampaulc
- **许可**：MIT
- **原始许可文件**：[`tools/unpack/lumix-upd-toolkit/LICENSE`](tools/unpack/lumix-upd-toolkit/LICENSE)
- **用途**：离线解包 Panasonic / Leica / Fujifilm 官方 UPD 固件包，用于本项目对固件分区（06_compress_pr / 09_postboot3_r / 11_postboot5_r）的只读静态分析。本项目**不对其做任何修改**，仅在文档中给出调用命令。

---

## 2. 关于固件派生数据

- **位置**：[`data/prores_modes_table.csv`](data/prores_modes_table.csv)、[`data/originals_manifest.json`](data/originals_manifest.json)
- **性质**：由作者**自行获取**的官方固件中提取的**结构化事实数据**（模式表记录的数值字段、关键指令的虚拟地址与哈希值），用于互操作性研究与离线回归测试。
- **不包含**：任何厂商固件镜像本体、任何可执行代码、任何厂商专有素材或界面资源。
- **版权说明**：原始固件版权归 Panasonic Corporation 所有；本仓库仅收录为验证互操作性所必需的最小事实性数据，不构成对固件的再分发。

---

## 3. 预编译载荷

- **位置**：[`payloads/`](payloads/)、[`dist_sd_card/`](dist_sd_card/)
- **性质**：由本仓库 [`tools/mlprores.py`](tools/mlprores.py) 与 [`tools/mlmenu_prores.py`](tools/mlmenu_prores.py) **100% 原创生成**的 ARM64 载荷（S9C1 容器 / S9M1 插件），源码可逐字节复现（见 `python tools/verify_project.py`）。
- **许可**：同本项目 MIT。
