package com.iriscode.s9prores

/**
 * Byte-exact port of tools/mlservice.py service-mode packet builders (04DA:2370).
 * Control OUT: bmRequestType=0x40 bRequest=0 Value=0 Index=0|1 Len=0 (1500 ms)
 * Bulk OUT EP 0x01 / Bulk IN EP 0x81.
 */
object ServicePackets {

    fun pktShort(cmd: Int): ByteArray {
        val b = ByteArray(16)
        b[0] = 0x08
        b[1] = 0x00
        b[2] = 0xFF.toByte()
        b[3] = (cmd and 0xFF).toByte()
        var s = 0
        for (i in 1 until 14) s += b[i].toInt() and 0xFF
        b[14] = (s and 0xFF).toByte()
        b[15] = 0x00
        return b
    }

    fun decodeShort(resp: ByteArray, expectedCmd: Int): ByteArray {
        require(resp.size == 16) { "short reply len=${resp.size} (expected 16): ${HexUtil.hex(resp)}" }
        require(
            (resp[0].toInt() and 0xFF) == 0x08 && (resp[1].toInt() and 0xFF) == 0x00 &&
                (resp[2].toInt() and 0xFF) == 0xFF && (resp[3].toInt() and 0xFF) == (expectedCmd and 0xFF)
        ) { "short reply header mismatch: ${HexUtil.hex(resp)}" }
        require((resp[15].toInt() and 0xFF) == 0x00) { "short reply tail != 0x00: ${HexUtil.hex(resp)}" }
        var s = 0
        for (i in 1 until 14) s += resp[i].toInt() and 0xFF
        require((resp[14].toInt() and 0xFF) == (s and 0xFF)) { "short reply checksum mismatch: ${HexUtil.hex(resp)}" }
        return resp.copyOfRange(4, 14)
    }

    fun pktSelector(value: Int): ByteArray {
        require(value == 0 || value == 1) { "selector value must be 0 or 1" }
        val b = pktShort(0x34)
        b[4] = 0x40
        b[5] = 0x93.toByte()
        b[6] = (value and 0xFF).toByte()
        b[7] = 0x00
        b[8] = 0x10
        var s = 0
        for (i in 1 until 14) s += b[i].toInt() and 0xFF
        b[14] = (s and 0xFF).toByte()
        return b
    }

    fun pktCbw(length: Int): ByteArray {
        val b = ByteArray(31)
        byteArrayOf(0x55, 0x53, 0x42, 0x43, 0x00, 0x01, 0x02, 0x03).copyInto(b, 0)
        b[8] = (length and 0xFF).toByte()
        b[9] = ((length ushr 8) and 0xFF).toByte()
        b[10] = ((length ushr 16) and 0xFF).toByte()
        b[11] = ((length ushr 24) and 0xFF).toByte()
        b[12] = 0x80.toByte()
        b[14] = 0x0C
        b[15] = 0xE5.toByte()
        return b
    }

    fun pktConfig(bank: Int, live: Boolean): ByteArray {
        require(bank == 0x10 || (bank == 0x11 && !live)) { "unsupported config bank=0x${bank.toString(16)} live=$live" }
        val b = pktCbw(0x2000)
        b[17] = 0x3E
        b[18] = (bank and 0xFF).toByte()
        b[19] = 0x00
        b[20] = 0x90.toByte()
        b[21] = 0x00
        b[22] = 0x20
        b[23] = (if (live) 0x02 else 0x00).toByte()
        return b
    }

    fun pktFwBlock(): ByteArray {
        val b = pktCbw(0x18)
        b[17] = 0xA3.toByte()
        return b
    }

    fun validateCsw(csw: ByteArray, expectedLen: Int) {
        require(csw.size == 13) { "CSW len=${csw.size} (expected 13): ${HexUtil.hex(csw)}" }
        val sig = byteArrayOf(0x55, 0x53, 0x42, 0x53, 0x00, 0x01, 0x02, 0x03)
        for (i in 0 until 8) require(csw[i] == sig[i]) { "CSW signature mismatch: ${HexUtil.hex(csw)}" }
        require((csw[12].toInt() and 0xFF) == 0x00) { "CSW status=0x${(csw[12].toInt() and 0xFF).toString(16)} non-zero" }
        val residue = HexUtil.u32le(csw, 8)
        require(residue == 0L || residue == expectedLen.toLong()) { "CSW residue=$residue unexpected" }
    }
}
