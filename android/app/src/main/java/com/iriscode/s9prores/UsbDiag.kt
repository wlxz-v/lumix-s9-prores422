package com.iriscode.s9prores

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager

/**
 * USB 总线诊断：不依赖相机、不依赖权限，直接把 UsbManager.deviceList 里
 * 每一个设备的 VID/PID、接口类、端点方向、maxPacketSize 全部摊开。
 *
 * 判定依据（Android USB Host 不直接暴露链路速率，用端点包长反推）：
 *   bulk maxPacketSize = 1024 -> SuperSpeed  USB 3.x（服务模式要求的链路）
 *   bulk maxPacketSize = 512  -> HighSpeed   USB 2.0（服务模式握手会被拒）
 *   bulk maxPacketSize = 64   -> FullSpeed   USB 1.1
 *   deviceList 为空           -> 手机侧根本没枚举（OTG / DRP / 线材问题）
 */
object UsbDiag {

    data class Result(
        val text: String,
        val deviceCount: Int,
        val serviceFound: Boolean,
        val serialFound: Boolean,
        val bulkMaxPacket: Int
    ) {
        val linkSpeed: String
            get() = when {
                bulkMaxPacket >= 1024 -> "USB 3.x SuperSpeed (1024B/包)"
                bulkMaxPacket >= 512 -> "USB 2.0 HighSpeed (512B/包)"
                bulkMaxPacket in 1..511 -> "USB 1.1 FullSpeed (${bulkMaxPacket}B/包)"
                else -> "未发现 Bulk 端点"
            }
    }

    private fun h(v: Int) = String.format("%04X", v)

    private fun ifaceClassText(cls: Int, sub: Int, proto: Int): String = when (cls) {
        UsbConstants.USB_CLASS_VENDOR_SPEC -> "厂商自定义 0xFF/${sub.toString(16)}/${proto.toString(16)}"
        UsbConstants.USB_CLASS_COMM -> "CDC 通信 0x02"
        UsbConstants.USB_CLASS_CDC_DATA -> "CDC 数据 0x0A"
        UsbConstants.USB_CLASS_MASS_STORAGE -> "U 盘 / 存储 0x08"
        UsbConstants.USB_CLASS_VIDEO -> "视频 0x0E"
        UsbConstants.USB_CLASS_HID -> "HID 0x03"
        UsbConstants.USB_CLASS_AUDIO -> "音频 0x01"
        UsbConstants.USB_CLASS_PER_INTERFACE -> "按接口定义 0x00"
        else -> "class 0x${cls.toString(16)}/${sub.toString(16)}/${proto.toString(16)}"
    }

    fun scan(usbManager: UsbManager): Result {
        val sb = StringBuilder()
        val devices = usbManager.deviceList
        var serviceFound = false
        var serialFound = false
        var bulkMax = 0

        sb.append("USB 总线扫描：枚举到 ${devices.size} 个设备\n")
        if (devices.isEmpty()) {
            sb.append("\n列表为空 —— 手机完全没有枚举到 USB 设备。\n")
            sb.append("按顺序排查：\n")
            sb.append("  1) 系统「OTG / USB 连接」开关是否打开（ColorOS / OriginOS 默认关闭，且 10 分钟自动关）\n")
            sb.append("  2) 是否 C-to-C 直连：手机可能被 PD 协商成从设备（给相机供电），此时手机不是 Host\n")
            sb.append("  3) 线材是否只有充电芯（无数据差分对 / 无 SuperSpeed 对）\n")
            sb.append("  4) 是否先插线后进服务模式：必须先在相机上进入服务模式，再插线\n")
            sb.append("建议改用「USB-A 母口 OTG 转接头 + 电脑上已验证跑通的那根 A-to-C 数据线」。\n")
        }

        for (d in devices.values.sortedBy { it.vendorId * 65536 + it.productId }) {
            val isService = d.vendorId == S9Config.USB_VID && d.productId == S9Config.USB_PID
            val isSerial = d.vendorId == S9Config.USB_VID && d.productId == S9Config.USB_PID_SERIAL
            if (isService) serviceFound = true
            if (isSerial) serialFound = true

            val tag = when {
                isService -> "  ← 服务模式目标 04DA:2370"
                isSerial -> "  ← 串口目标 04DA:FFFE"
                d.vendorId == S9Config.USB_VID -> "  ← Panasonic 设备（非目标 PID）"
                else -> ""
            }
            sb.append("\n● ${h(d.vendorId)}:${h(d.productId)}  ${d.deviceName}  id=${d.deviceId}$tag\n")
            sb.append("   接口数=${d.interfaceCount}\n")

            for (i in 0 until d.interfaceCount) {
                val itf = d.getInterface(i)
                sb.append("   [${i}] ${ifaceClassText(itf.interfaceClass, itf.interfaceSubclass, itf.interfaceProtocol)}")
                sb.append("  id=${itf.id}  端点=${itf.endpointCount}\n")
                for (e in 0 until itf.endpointCount) {
                    val ep = itf.getEndpoint(e)
                    val dir = if (ep.direction == UsbConstants.USB_DIR_IN) "IN " else "OUT"
                    val type = when (ep.type) {
                        UsbConstants.USB_ENDPOINT_XFER_BULK -> "BULK"
                        UsbConstants.USB_ENDPOINT_XFER_INT -> "INT "
                        UsbConstants.USB_ENDPOINT_XFER_ISOC -> "ISOC"
                        else -> "CTRL"
                    }
                    sb.append("        EP 0x${String.format("%02X", ep.address)} $dir $type  maxPacket=${ep.maxPacketSize}\n")
                    if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                        bulkMax = maxOf(bulkMax, ep.maxPacketSize)
                    }
                }
            }
        }

        sb.append("\n—— 结论 ——\n")
        sb.append("最大 Bulk 包长：${if (bulkMax == 0) "无" else "$bulkMax"}\n")
        sb.append("链路判定：${when {
            bulkMax >= 1024 -> "USB 3.x SuperSpeed —— 满足服务模式链路要求"
            bulkMax >= 512 -> "USB 2.0 HighSpeed —— 服务模式大概率握手失败（需 USB 3.0 口/线）"
            bulkMax in 1..511 -> "USB 1.1 FullSpeed —— 不满足要求"
            else -> "无 Bulk 端点 —— 没有可用数据链路"
        }}\n")
        sb.append("04DA:2370 服务模式：${if (serviceFound) "已枚举" else "未枚举"}\n")
        sb.append("04DA:FFFE 串口模式：${if (serialFound) "已枚举" else "未枚举"}\n")

        return Result(sb.toString(), devices.size, serviceFound, serialFound, bulkMax)
    }
}
