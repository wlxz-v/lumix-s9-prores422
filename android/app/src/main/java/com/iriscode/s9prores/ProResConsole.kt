package com.iriscode.s9prores

import java.io.IOException

/**
 * Byte-exact port of tools/mlprores.py live-COMx helpers (dq / eq / install / mode /
 * status / uninstall) and web/index.html doInstall/doMode/doStatus/doUninstall.
 */
class ProResConsole(private val serial: CdcAcmSerial) {

    private val dqRe = Regex("([0-9A-Fa-f]{16}):\\s*([0-9A-Fa-f]{16})\\s+([0-9A-Fa-f]{16})")

    private fun hex(v: Long): String = java.lang.Long.toHexString(v)

    fun dqBytes(addr: Long, nBytes: Int): ByteArray {
        val out = ByteArray(nBytes)
        var pos = 0
        var off = 0
        while (off < nBytes) {
            val cur = addr + off
            val resp = serial.cmd("dq ${hex(cur)}", 750)
            val m = dqRe.find(resp) ?: throw IOException("dq 0x${hex(cur)} 解析失败: ${resp.take(120)}")
            val q0 = HexUtil.parseUnsignedHex(m.groupValues[2])
            val q1 = HexUtil.parseUnsignedHex(m.groupValues[3])
            for (i in 0 until 8) if (pos < nBytes) out[pos++] = ((q0 ushr (8 * i)) and 0xFF).toByte()
            for (i in 0 until 8) if (pos < nBytes) out[pos++] = ((q1 ushr (8 * i)) and 0xFF).toByte()
            off += 16
        }
        return out
    }

    fun eqQwords(addr: Long, hexes: Array<String>) {
        for (i in hexes.indices) {
            serial.cmd("eq ${hex(addr + i * 8L)} ${hexes[i]}", 500, 70)
        }
    }

    private fun buildCtlBytes(level: Int, forceMode: Int, resMask: Int): ByteArray {
        val b = ByteArray(32)
        fun put32(off: Int, v: Int) {
            b[off] = (v and 0xFF).toByte()
            b[off + 1] = ((v ushr 8) and 0xFF).toByte()
            b[off + 2] = ((v ushr 16) and 0xFF).toByte()
            b[off + 3] = ((v ushr 24) and 0xFF).toByte()
        }
        put32(0, S9Config.CTL_MAGIC)
        put32(4, level)
        put32(8, forceMode)
        put32(12, resMask)
        return b
    }

    /** Verify the camera identity (DC-S9 / FW 0210). Returns the raw version text. */
    fun identity(): String {
        serial.cmd("", 400)
        var ver = serial.cmd("version", 900)
        if (!ver.contains(S9Config.TARGET_MODEL) || !ver.contains(S9Config.TARGET_VERSION)) {
            ver += serial.cmd("version", 900)
        }
        if (!ver.contains(S9Config.TARGET_MODEL) || !ver.contains(S9Config.TARGET_VERSION)) {
            throw IOException("身份核验失败：期望 ${S9Config.TARGET_MODEL} ${S9Config.TARGET_VERSION}，实际: ${ver.take(120)}")
        }
        return ver
    }

    fun install(level: Int, enable4k: Boolean, log: (String, String) -> Unit) {
        val resMask = if (enable4k) S9Config.DEFAULT_RES_MASK else S9Config.FHD_ONLY_RES_MASK
        log("开始安装：level=$level，res_mask=0x${resMask.toString(16)}，4K补丁=${if (enable4k) "开启" else "跳过"}", "")

        // 1. dispatcher
        val dispQ = S9Config.DISPATCHER_QWORDS
        val dispBytes = HexUtil.hexQwordsToBytes(dispQ)
        log("[1/4] 写入 ${dispBytes.size} B 智能派发器 -> 0x${hex(S9Config.CODE_VA)}...", "")
        eqQwords(S9Config.CODE_VA, dispQ)
        val rbDisp = dqBytes(S9Config.CODE_VA, dispBytes.size)
        if (!HexUtil.u8Equal(rbDisp, dispBytes)) throw IOException("派发器 RAM 回读校验不一致！")
        log("[1/4] 派发器 ${dispBytes.size} B 回读 100% 一致。", "ok")

        // 2. control block
        val ctl = buildCtlBytes(level, 0, resMask)
        log("[2/4] 写入 32 B 控制块 -> 0x${hex(S9Config.CTL_VA)}...", "")
        eqQwords(S9Config.CTL_VA, HexUtil.bytesToQwordHexes(ctl))
        val rbCtl = dqBytes(S9Config.CTL_VA, 32)
        if (!HexUtil.u8Equal(rbCtl, ctl)) throw IOException("控制块 RAM 回读校验不一致！")
        log("[2/4] 控制块回读一致。", "ok")

        // 3. 4K/C4K Bank-7 patch
        if (enable4k) {
            val cur4k = HexUtil.qwordHexLE(dqBytes(S9Config.PRORES4K_ADDR, 8), 0)
            if (cur4k == S9Config.PRORES4K_NOP_QWORD) {
                log("[3/4] 4K Bank-7 补丁 @ 0x${hex(S9Config.PRORES4K_ADDR)} 已激活。", "ok")
            } else if (cur4k == S9Config.PRORES4K_ORIG_QWORD) {
                log("[3/4] 写入 4K Bank-7 单指令补丁 (csel -> nop) @ 0x${hex(S9Config.PRORES4K_ADDR)}...", "")
                eqQwords(S9Config.PRORES4K_ADDR, arrayOf(S9Config.PRORES4K_NOP_QWORD))
                val rb4 = HexUtil.qwordHexLE(dqBytes(S9Config.PRORES4K_ADDR, 8), 0)
                if (rb4 != S9Config.PRORES4K_NOP_QWORD) throw IOException("4K 补丁回读不一致: 0x$rb4")
                log("[3/4] 4K Bank-7 补丁回读验证通过。", "ok")
            } else {
                throw IOException("0x${hex(S9Config.PRORES4K_ADDR)} 当前值异常 (0x$cur4k)，为安全中止！")
            }
        } else {
            log("[3/4] 已选择仅 FHD 模式，跳过 4K Bank-7 补丁。", "")
        }

        // 4. hook
        log("[4/4] 挂接录制入口钩子 0x${hex(S9Config.HOOK_ADDR)} -> bl 0x${hex(S9Config.CODE_VA)}...", "")
        eqQwords(S9Config.HOOK_ADDR, arrayOf(S9Config.HOOK_PATCH_QWORD))
        val rbHook = HexUtil.qwordHexLE(dqBytes(S9Config.HOOK_ADDR, 8), 0)
        if (rbHook != S9Config.HOOK_PATCH_QWORD) throw IOException("Hook 回读不一致: 0x$rbHook")

        log("全部安装并回读校验通过！现在可安全拔掉 USB 线，在相机原生菜单中自由切换录制。", "ok")
        status(log)
    }

    fun mode(level: Int, enable4k: Boolean, log: (String, String) -> Unit) {
        val cur = dqBytes(S9Config.CTL_VA, 32)
        val magic = HexUtil.u32le(cur, 0)
        if (magic != (S9Config.CTL_MAGIC.toLong() and 0xFFFFFFFFL)) {
            throw IOException("控制块尚未初始化，请先执行「一键安装并校验」。")
        }
        val resMask = if (enable4k) S9Config.DEFAULT_RES_MASK else S9Config.FHD_ONLY_RES_MASK
        val head = buildCtlBytes(level, 0, resMask).copyOfRange(0, 16)
        eqQwords(S9Config.CTL_VA, HexUtil.bytesToQwordHexes(head))
        log("已热切换策略 -> level=$level (res_mask=0x${resMask.toString(16)})", "ok")
        status(log)
    }

    fun status(log: (String, String) -> Unit) {
        val hookHex = HexUtil.qwordHexLE(dqBytes(S9Config.HOOK_ADDR, 8), 0)
        val p4kHex = HexUtil.qwordHexLE(dqBytes(S9Config.PRORES4K_ADDR, 8), 0)
        val ctl = dqBytes(S9Config.CTL_VA, 32)
        val magic = HexUtil.u32le(ctl, 0)
        val lvl = HexUtil.u32le(ctl, 4)
        val rmask = HexUtil.u32le(ctl, 12)
        val lastIn = HexUtil.u32le(ctl, 16)
        val lastOut = HexUtil.u32le(ctl, 20)
        val lastFreq = HexUtil.u32le(ctl, 24)
        val hits = HexUtil.u32le(ctl, 28)

        val hookState = when (hookHex) {
            S9Config.HOOK_ORIG_QWORD -> "STOCK (原厂)"
            S9Config.HOOK_PATCH_QWORD -> "ACTIVE (已激活)"
            else -> "CUSTOM (0x$hookHex)"
        }
        val p4kState = when (p4kHex) {
            S9Config.PRORES4K_NOP_QWORD -> "PATCHED (Bank-7 1036MB)"
            S9Config.PRORES4K_ORIG_QWORD -> "STOCK (原厂)"
            else -> "OTHER (0x$p4kHex)"
        }
        val initialized = magic == (S9Config.CTL_MAGIC.toLong() and 0xFFFFFFFFL)
        log("Hook=$hookState | 4K=$p4kState | Level=${if (initialized) lvl else "uninit"} | mask=0x${rmask.toString(16)}", "ok")
        if (initialized) {
            log("  遥测 last: 0x${lastIn.toString(16)} -> 0x${lastOut.toString(16)} (freq=$lastFreq, hits=$hits)", "")
        }
    }

    fun uninstall(log: (String, String) -> Unit) {
        eqQwords(S9Config.HOOK_ADDR, arrayOf(S9Config.HOOK_ORIG_QWORD))
        val rbH = HexUtil.qwordHexLE(dqBytes(S9Config.HOOK_ADDR, 8), 0)
        if (rbH != S9Config.HOOK_ORIG_QWORD) throw IOException("Hook 还原校验失败: 0x$rbH")
        log("已还原 0x${hex(S9Config.HOOK_ADDR)} 为原厂指令。", "ok")

        val cur4k = HexUtil.qwordHexLE(dqBytes(S9Config.PRORES4K_ADDR, 8), 0)
        if (cur4k == S9Config.PRORES4K_NOP_QWORD) {
            eqQwords(S9Config.PRORES4K_ADDR, arrayOf(S9Config.PRORES4K_ORIG_QWORD))
            val rb4 = HexUtil.qwordHexLE(dqBytes(S9Config.PRORES4K_ADDR, 8), 0)
            if (rb4 != S9Config.PRORES4K_ORIG_QWORD) throw IOException("4K 补丁还原校验失败: 0x$rb4")
            log("已还原 0x${hex(S9Config.PRORES4K_ADDR)} 为原厂指令。", "ok")
        } else {
            log("0x${hex(S9Config.PRORES4K_ADDR)} 已为原厂状态。", "")
        }
        status(log)
    }
}
