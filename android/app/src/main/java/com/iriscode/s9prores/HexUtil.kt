package com.iriscode.s9prores

/** Little-endian / hex helpers shared by the USB and serial layers. */
object HexUtil {

    fun hex(b: ByteArray): String = b.joinToString(" ") { "%02x".format(it.toInt() and 0xFF) }

    fun u16le(b: ByteArray, off: Int): Int =
        (b[off].toInt() and 0xFF) or ((b[off + 1].toInt() and 0xFF) shl 8)

    fun u32le(b: ByteArray, off: Int): Long =
        (b[off].toLong() and 0xFF) or
            ((b[off + 1].toLong() and 0xFF) shl 8) or
            ((b[off + 2].toLong() and 0xFF) shl 16) or
            ((b[off + 3].toLong() and 0xFF) shl 24)

    /** 8 little-endian bytes at [off] -> 16 hex chars (unsigned). */
    fun qwordHexLE(b: ByteArray, off: Int): String {
        var q = 0L
        for (i in 0 until 8) q = q or ((b[off + i].toLong() and 0xFF) shl (8 * i))
        return java.lang.Long.toHexString(q).padStart(16, '0')
    }

    fun bytesToQwordHexes(u8: ByteArray): Array<String> {
        require(u8.size % 8 == 0) { "length must be multiple of 8" }
        val n = u8.size / 8
        return Array(n) { idx -> qwordHexLE(u8, idx * 8) }
    }

    /** Parse a 1..16 digit hex string as an unsigned 64-bit value (two's-complement Long). */
    fun parseUnsignedHex(s: String): Long {
        var v = 0L
        for (c in s) {
            val d = when (c) {
                in '0'..'9' -> c - '0'
                in 'a'..'f' -> c - 'a' + 10
                in 'A'..'F' -> c - 'A' + 10
                else -> throw IllegalArgumentException("not hex: $c")
            }
            v = (v shl 4) or d.toLong()
        }
        return v
    }

    fun hexQwordsToBytes(hexes: Array<String>): ByteArray {
        val out = ByteArray(hexes.size * 8)
        for (idx in hexes.indices) {
            val q = parseUnsignedHex(hexes[idx])
            for (i in 0 until 8) out[idx * 8 + i] = ((q ushr (8 * i)) and 0xFF).toByte()
        }
        return out
    }

    fun u8Equal(a: ByteArray, b: ByteArray): Boolean = a.contentEquals(b)
}
