package com.iriscode.s9prores

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbManager
import java.io.IOException

/**
 * Phase 1: service-mode raw USB transport on 04DA:2370 (vendor interface 0xFF/0xA0/0xB0).
 * Byte-exact port of tools/mlservice.py S9ServiceUSB.
 */
class ServiceModeSession private constructor(
    private val connection: UsbDeviceConnection,
    private val outEp: UsbEndpoint,
    private val inEp: UsbEndpoint,
    val device: UsbDevice
) {

    data class Probe(
        val modelId: String,
        val wLive: Int,
        val w10: Int,
        val w11: Int,
        val a3Ascii: String,
        val cfgLive: ByteArray,
        val cfg10: ByteArray,
        val cfg11: ByteArray
    )

    private fun control(wIndex: Int) {
        val r = connection.controlTransfer(0x40, 0x00, 0x0000, wIndex, null, 0, 1500)
        if (r < 0) throw IOException("controlTransfer(wIndex=$wIndex) failed: $r")
    }

    private fun bulkOut(data: ByteArray) {
        val n = connection.bulkTransfer(outEp, data, data.size, 2000)
        if (n != data.size) throw IOException("bulkOut short write $n/${data.size}")
    }

    private fun bulkIn(maxLen: Int): ByteArray {
        val buf = ByteArray(maxLen)
        val n = connection.bulkTransfer(inEp, buf, maxLen, 2000)
        if (n < 0) throw IOException("bulkIn failed: $n")
        return buf.copyOf(n)
    }

    private fun exchange(pkt: ByteArray, expectedCmd: Int): ByteArray {
        control(0)
        bulkOut(pkt)
        Thread.sleep(100)
        control(1)
        var resp = bulkIn(0x400)
        if (resp.size == 1 && resp[0] == 0x08.toByte()) {
            control(1)
            resp = bulkIn(0x400)
        }
        return ServicePackets.decodeShort(resp, expectedCmd)
    }

    private fun readCbw(cbw: ByteArray): ByteArray {
        val expectedLen = HexUtil.u32le(cbw, 8).toInt()
        bulkOut(cbw)
        Thread.sleep(100)
        val out = ByteArray(expectedLen)
        var got = 0
        while (got < expectedLen) {
            val chunk = bulkIn(maxOf(expectedLen - got, 0x400))
            if (chunk.isEmpty()) break
            if (got + chunk.size > expectedLen) throw IOException("CBW overflow: ${got + chunk.size} > $expectedLen")
            chunk.copyInto(out, got)
            got += chunk.size
        }
        if (got != expectedLen) throw IOException("CBW data len=$got != expected $expectedLen")
        var csw = bulkIn(0x400)
        if (csw.isEmpty()) csw = bulkIn(0x400)
        ServicePackets.validateCsw(csw, expectedLen)
        return out
    }

    fun probe(): Probe {
        val p02 = exchange(ServicePackets.pktShort(0x02), 0x03)
        val modelId = String(p02.copyOfRange(0, 7), Charsets.US_ASCII)
        exchange(ServicePackets.pktShort(0x73), 0x74)
        val a3 = readCbw(ServicePackets.pktFwBlock())
        val a3Ascii = String(a3, Charsets.US_ASCII).map { if (it.code in 0x20..0x7e) it else '.' }.joinToString("")
        val cfgLive = readCbw(ServicePackets.pktConfig(0x10, true))
        val cfg10 = readCbw(ServicePackets.pktConfig(0x10, false))
        val cfg11 = readCbw(ServicePackets.pktConfig(0x11, false))
        val wLive = HexUtil.u16le(cfgLive, 0x680)
        val w10 = HexUtil.u16le(cfg10, 0x680)
        val w11 = HexUtil.u16le(cfg11, 0x680)
        return Probe(modelId, wLive, w10, w11, a3Ascii, cfgLive, cfg10, cfg11)
    }

    /** Set RAM word 9340 = value (0 or 1). Returns a human message; throws on unsafe state. */
    fun setSelector(value: Int, log: (String, String) -> Unit): String {
        val st = probe()
        if (st.modelId != "DSCD641") throw IOException("机型不匹配 (${st.modelId} != DSCD641)，已中止")
        if (st.w10 != 0 || st.w11 != 0) throw IOException("EEPROM 保存区 9340 非零 (${st.w10}/${st.w11})，已中止")
        if (value == 1 && st.wLive == 1) {
            return "RAM 9340 已经是 0x0001！请保持相机开机，拔插 USB 线以枚举串口。"
        }
        if (value == 1 && st.wLive != 0) throw IOException("RAM 9340=0x${st.wLive.toString(16)} 非预期值，已中止")

        log("发送纯 RAM 指令 selector(9340 <- $value)...", "")
        val ack = exchange(ServicePackets.pktSelector(value), 0x01)
        if (!ack.all { it == 0.toByte() }) throw IOException("非零 ACK: ${HexUtil.hex(ack)}")

        val afterLive = readCbw(ServicePackets.pktConfig(0x10, true))
        val expected = st.cfgLive.copyOf()
        expected[0x680] = (value and 0xFF).toByte()
        expected[0x681] = 0x00
        if (!HexUtil.u8Equal(afterLive, expected)) throw IOException("RAM 写后逐字节比对失败！")

        val after10 = readCbw(ServicePackets.pktConfig(0x10, false))
        val after11 = readCbw(ServicePackets.pktConfig(0x11, false))
        if (!HexUtil.u8Equal(after10, st.cfg10) || !HexUtil.u8Equal(after11, st.cfg11)) {
            throw IOException("EEPROM 保存区发生意外变化！")
        }
        return if (value == 1) {
            "校验通过：仅修改 RAM 偏移 0x680 (9340=1)；EEPROM 0x10/0x11 零改动。请保持开机，拔插 USB 线进入串口模式。"
        } else {
            "校验通过：RAM 9340 已复位为 0（仅 RAM，零 flash 写）。"
        }
    }

    fun close() {
        try { connection.close() } catch (_: Throwable) {}
    }

    companion object {
        /** 7-ASCII model id reported by the service-mode firmware (distinct from the "DC-S9" marketing name). */
        const val SERVICE_MODEL_ID = "DSCD641"

        fun findDevice(usbManager: UsbManager): UsbDevice? =
            usbManager.deviceList.values.firstOrNull {
                it.vendorId == S9Config.USB_VID && it.productId == S9Config.USB_PID
            }

        fun open(usbManager: UsbManager, device: UsbDevice): ServiceModeSession {
            var ifaceIdx = -1
            var outEp: UsbEndpoint? = null
            var inEp: UsbEndpoint? = null
            for (i in 0 until device.interfaceCount) {
                val itf = device.getInterface(i)
                if (itf.interfaceClass == UsbConstants.USB_CLASS_VENDOR_SPEC &&
                    itf.interfaceSubclass == 0xA0 && itf.interfaceProtocol == 0xB0
                ) {
                    ifaceIdx = i
                    for (e in 0 until itf.endpointCount) {
                        val ep = itf.getEndpoint(e)
                        if (ep.direction == UsbConstants.USB_DIR_OUT) outEp = ep
                        else if (ep.direction == UsbConstants.USB_DIR_IN) inEp = ep
                    }
                    break
                }
            }
            if (ifaceIdx < 0) {
                // fallback: first interface with a bulk OUT+IN pair
                for (i in 0 until device.interfaceCount) {
                    val itf = device.getInterface(i)
                    var o: UsbEndpoint? = null; var n: UsbEndpoint? = null
                    for (e in 0 until itf.endpointCount) {
                        val ep = itf.getEndpoint(e)
                        if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                            if (ep.direction == UsbConstants.USB_DIR_OUT) o = ep else n = ep
                        }
                    }
                    if (o != null && n != null) { ifaceIdx = i; outEp = o; inEp = n; break }
                }
            }
            if (ifaceIdx < 0 || outEp == null || inEp == null) {
                throw IOException("未找到 04DA:2370 的服务模式接口 (class 0xFF/0xA0/0xB0)")
            }
            val conn = usbManager.openDevice(device) ?: throw IOException("openDevice 失败（请确认已授予 USB 权限）")
            val iface = device.getInterface(ifaceIdx)
            // 必须先 claim 再动接口：未占用前发 SET_INTERFACE 会被松下私有接口 STALL，
            // 桌面端 mlservice.py 也从不发这个请求。
            var claimed = conn.claimInterface(iface, false)
            if (!claimed) claimed = conn.claimInterface(iface, true)
            if (!claimed) {
                conn.close()
                throw IOException("claimInterface 失败（接口可能被相机端固件占用，或需要重新插拔）")
            }
            return ServiceModeSession(conn, outEp, inEp, device)
        }
    }
}
