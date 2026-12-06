package com.iriscode.s9prores

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.IOException

/**
 * Phase 2 transport: minimal CDC-ACM serial over Android USB Host API
 * (no external library). Talks to the camera's console after RAM 9340=1 makes it
 * re-enumerate as 04DA:FFFE. Line settings 115200 8N1, CR-terminated commands,
 * exactly like mlconsole.Console on Windows (\\.\\COMx usbser.sys).
 *
 * Standard CDC-ACM descriptor: a Communication interface (class 0x02) carrying the
 * class requests, plus a Data interface (class 0x0A) with one bulk OUT + one bulk IN.
 * If the device exposes a single vendor interface with a bulk pair, that pair is used
 * and class requests are sent to it.
 */
class CdcAcmSerial(private val usbManager: UsbManager, val device: UsbDevice) {

    private var conn: UsbDeviceConnection? = null
    private var controlIface: UsbInterface? = null
    private var outEp: UsbEndpoint? = null
    private var inEp: UsbEndpoint? = null

    val isOpen: Boolean get() = conn != null

    fun open() {
        val c = usbManager.openDevice(device) ?: throw IOException("openDevice 失败（请确认已授予 USB 权限）")

        var comm: UsbInterface? = null
        var data: UsbInterface? = null
        for (i in 0 until device.interfaceCount) {
            val itf = device.getInterface(i)
            if (itf.interfaceClass == UsbConstants.USB_CLASS_COMM) comm = itf
            if (itf.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA) data = itf
        }
        var dOut: UsbEndpoint? = null
        var dIn: UsbEndpoint? = null

        if (data == null) {
            // Vendor-specific / non-standard CDC: pick the first interface with a bulk IN+OUT pair.
            for (i in 0 until device.interfaceCount) {
                val itf = device.getInterface(i)
                var o: UsbEndpoint? = null; var n: UsbEndpoint? = null
                for (e in 0 until itf.endpointCount) {
                    val ep = itf.getEndpoint(e)
                    if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                        if (ep.direction == UsbConstants.USB_DIR_OUT) o = ep else n = ep
                    }
                }
                if (o != null && n != null) { data = itf; dOut = o; dIn = n; break }
            }
        } else {
            for (e in 0 until data!!.endpointCount) {
                val ep = data!!.getEndpoint(e)
                if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                    if (ep.direction == UsbConstants.USB_DIR_OUT) dOut = ep else dIn = ep
                }
            }
        }
        val d = data ?: throw IOException("04DA:${"%04X".format(device.productId)} 未找到 CDC 数据接口")
        if (dOut == null || dIn == null) throw IOException("CDC 数据端点缺失")
        val ctl = comm ?: d

        // 先占用再切接口：claim 之前的 SET_INTERFACE 在 CDC 上会被内核 usbfs 拒绝/STALL。
        if (!c.claimInterface(d, true)) { c.close(); throw IOException("claimInterface(数据口) 失败") }
        try { c.setInterface(d) } catch (_: Throwable) {}
        if (ctl !== d) {
            try { c.claimInterface(ctl, true) } catch (_: Throwable) {}
        }

        conn = c
        controlIface = ctl
        outEp = dOut
        inEp = dIn
        setLineCoding(115200)
        setControlLineState(dtr = true, rts = true)
    }

    private fun setLineCoding(baud: Int) {
        val c = conn!!
        val iface = controlIface!!
        val p = ByteArray(7)
        p[0] = (baud and 0xFF).toByte()
        p[1] = ((baud ushr 8) and 0xFF).toByte()
        p[2] = ((baud ushr 16) and 0xFF).toByte()
        p[3] = ((baud ushr 24) and 0xFF).toByte()
        p[4] = 0 // 1 stop bit
        p[5] = 0 // no parity
        p[6] = 8 // 8 data bits
        val r = c.controlTransfer(0x21, 0x20, 0, iface.id, p, p.size, 1000)
        if (r < 0) throw IOException("SET_LINE_CODING 失败: $r")
    }

    private fun setControlLineState(dtr: Boolean, rts: Boolean) {
        val c = conn!!
        val iface = controlIface!!
        var v = 0
        if (dtr) v = v or 0x01
        if (rts) v = v or 0x02
        val r = c.controlTransfer(0x21, 0x22, v, iface.id, null, 0, 1000)
        if (r < 0) throw IOException("SET_CONTROL_LINE_STATE 失败: $r")
    }

    fun write(data: ByteArray) {
        val n = conn!!.bulkTransfer(outEp, data, data.size, 2000)
        if (n != data.size) throw IOException("串口写短 $n/${data.size}")
    }

    private fun readOnce(bufSize: Int, timeoutMs: Int): ByteArray {
        val buf = ByteArray(bufSize)
        val n = conn!!.bulkTransfer(inEp, buf, bufSize, timeoutMs)
        return if (n > 0) buf.copyOf(n) else ByteArray(0)
    }

    /**
     * Send one line + CR and collect the reply, mirroring mlprores._cmd / mlconsole.Console.read:
     * stop on a line-leading prompt '>' , a trailing '>' , or when the link goes idle.
     */
    fun cmd(text: String, waitMs: Long = 700, idleMs: Long = 110): String {
        val sb = StringBuilder()
        write((text + "\r").toByteArray(Charsets.US_ASCII))
        val start = System.currentTimeMillis()
        var last = start
        while (System.currentTimeMillis() - start < waitMs) {
            val chunk = readOnce(4096, 60)
            if (chunk.isNotEmpty()) {
                sb.append(String(chunk, Charsets.UTF_8))
                last = System.currentTimeMillis()
            } else if (sb.isNotEmpty() && System.currentTimeMillis() - last > idleMs) {
                break
            }
            val s = sb.toString()
            if (s.contains("\n>") || s.endsWith(">")) break
            Thread.sleep(18)
        }
        return sb.toString()
    }

    fun close() {
        try { conn?.close() } catch (_: Throwable) {}
        conn = null
    }
}
