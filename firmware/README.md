# firmware/ — 原厂固件存放与解包说明（离线审计用）

> **日常真机使用不需要下载任何固件文件！**  
> 运行 `tools/mlservice.py`、`tools/mlprores.py install/mode/status/uninstall` 以及直接拷贝 `payloads/card-S9PRORES-4K.BIN` 到 SD 卡，均不依赖本目录中的固件二进制。

仅当你需要**独立审计原厂字节、离线运行 66/66 模式表交叉校验或复现解包流程**时，按以下步骤操作：

## 1. 获取官方 V2.10 固件原件

从 Panasonic 官方获取 DC-S9（`MC8259`）V2.10 固件 `S9___V21.bin`（172,915,712 B）。  
> **注意**：使用 `curl` 从松下官网 OSS 下载 `S9___V21.bin.zip` 时，必须带 Referer 头，否则返回 304 B `403 denied by Referer ACL`：
> ```bash
> curl -L -H "Referer: https://oss.panasonicshuma.cn/" -o firmware/S9___V21.bin.zip "<官方下载URL>"
> ```

解压后核对 SHA-256（必须完全一致）：
- `S9___V21.bin`：`598585177df951c760583f05ee36c742a79eb3ace598b6a88a1f2149b2b9f294`

## 2. 解包 UPD 容器并解压分区 06

在项目根目录执行（需 Node.js 18+ 与 Python 3）：

```powershell
# 1) 查看 UPD 信息（期望 MC8259 rev 0x0210, 55 partitions）
node tools/unpack/lumix-upd-toolkit/open-camera-firmware.mjs info firmware/S9___V21.bin

# 2) 使用 5 轮 AES-128-CBC 密钥解包全部分区到 firmware/
node tools/unpack/lumix-upd-toolkit/open-camera-firmware.mjs unpack ^
     firmware/S9___V21.bin firmware --key 1d7a4492d9c785ea27a4b1302b86fc12

# 3) LZ4 解压 06_compress_pr.bin -> 06_compress_pr.unpacked.bin (36,127,440 B)
python tools/unpack/unlz4_06.py firmware/06_compress_pr.bin firmware/06_compress_pr.unpacked.bin
```

## 3. 运行严格交叉校验

```powershell
python tools/verify_project.py --require-fw
```

也可通过环境变量 `LUMIX_FW_DIR` 指定外部已解包好的固件目录（例如 `set LUMIX_FW_DIR=<外部固件目录>`），无需重复拷贝大文件。
