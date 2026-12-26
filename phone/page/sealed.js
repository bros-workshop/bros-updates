// ChaCha20-Poly1305 (RFC 8439) for phone browsers, which keep crypto.subtle away from a page that isn't https.
// lib/sealed.py is its twin and says how the keys are made. test/t_sealed.py checks both against the RFC and each other.
const Sealed = (() => {
    "use strict"
    const first = [0x61707865, 0x3320646e, 0x79622d32, 0x6b206574]
    const words = b => new Uint32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength))

    // Twenty rounds over the 16 words of s, into out. `add` is false for HChaCha20.
    function rounds(s, out, at, add) {
        let a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7]
        let i = s[8], j = s[9], k = s[10], l = s[11], m = s[12], n = s[13], o = s[14], p = s[15]
        for (let r = 0; r < 10; r++) {
            a = a + e | 0; m ^= a; m = m << 16 | m >>> 16; i = i + m | 0; e ^= i; e = e << 12 | e >>> 20
            a = a + e | 0; m ^= a; m = m << 8 | m >>> 24; i = i + m | 0; e ^= i; e = e << 7 | e >>> 25
            b = b + f | 0; n ^= b; n = n << 16 | n >>> 16; j = j + n | 0; f ^= j; f = f << 12 | f >>> 20
            b = b + f | 0; n ^= b; n = n << 8 | n >>> 24; j = j + n | 0; f ^= j; f = f << 7 | f >>> 25
            c = c + g | 0; o ^= c; o = o << 16 | o >>> 16; k = k + o | 0; g ^= k; g = g << 12 | g >>> 20
            c = c + g | 0; o ^= c; o = o << 8 | o >>> 24; k = k + o | 0; g ^= k; g = g << 7 | g >>> 25
            d = d + h | 0; p ^= d; p = p << 16 | p >>> 16; l = l + p | 0; h ^= l; h = h << 12 | h >>> 20
            d = d + h | 0; p ^= d; p = p << 8 | p >>> 24; l = l + p | 0; h ^= l; h = h << 7 | h >>> 25
            a = a + f | 0; p ^= a; p = p << 16 | p >>> 16; k = k + p | 0; f ^= k; f = f << 12 | f >>> 20
            a = a + f | 0; p ^= a; p = p << 8 | p >>> 24; k = k + p | 0; f ^= k; f = f << 7 | f >>> 25
            b = b + g | 0; m ^= b; m = m << 16 | m >>> 16; l = l + m | 0; g ^= l; g = g << 12 | g >>> 20
            b = b + g | 0; m ^= b; m = m << 8 | m >>> 24; l = l + m | 0; g ^= l; g = g << 7 | g >>> 25
            c = c + h | 0; n ^= c; n = n << 16 | n >>> 16; i = i + n | 0; h ^= i; h = h << 12 | h >>> 20
            c = c + h | 0; n ^= c; n = n << 8 | n >>> 24; i = i + n | 0; h ^= i; h = h << 7 | h >>> 25
            d = d + e | 0; o ^= d; o = o << 16 | o >>> 16; j = j + o | 0; e ^= j; e = e << 12 | e >>> 20
            d = d + e | 0; o ^= d; o = o << 8 | o >>> 24; j = j + o | 0; e ^= j; e = e << 7 | e >>> 25
        }
        if (!add) {
            out.set([a, b, c, d, m, n, o, p])
            return
        }
        out[at] = a + s[0]; out[at + 1] = b + s[1]; out[at + 2] = c + s[2]; out[at + 3] = d + s[3]
        out[at + 4] = e + s[4]; out[at + 5] = f + s[5]; out[at + 6] = g + s[6]; out[at + 7] = h + s[7]
        out[at + 8] = i + s[8]; out[at + 9] = j + s[9]; out[at + 10] = k + s[10]; out[at + 11] = l + s[11]
        out[at + 12] = m + s[12]; out[at + 13] = n + s[13]; out[at + 14] = o + s[14]; out[at + 15] = p + s[15]
    }

    function subkey(key, salt) {
        const s = new Uint32Array(16), out = new Uint32Array(8)
        s.set(first); s.set(words(key), 4); s.set(words(salt), 12)
        rounds(s, out, 0, false)
        return new Uint8Array(out.buffer)
    }

    // The message number is the nonce: four zero bytes, then the number.
    function start(key, number) {
        const s = new Uint32Array(16)
        s.set(first); s.set(words(key), 4)
        s[14] = number >>> 0; s[15] = Math.floor(number / 4294967296)
        return s
    }

    // XOR the key stream over 64-byte blocks, in place. `room` is a whole number of blocks.
    function stream(s, room) {
        const stir = new Uint32Array(16)
        for (let at = 0; at < room.length; at += 16) {
            s[12]++
            rounds(s, stir, 0, true)
            for (let w = 0; w < 16; w++) room[at + w] ^= stir[w]
        }
    }

    // Poly1305 in six 22-bit limbs. Every product and sum stays below 2^53, so plain numbers hold them exactly.
    function tag(s, data, size) {
        const once = new Uint32Array(16), saved = s[12]
        s[12] = 0
        rounds(s, once, 0, true)
        s[12] = saved
        const M = 0x3fffff, S = 1 / 4194304
        const t0 = once[0] & 0x0fffffff, t1 = once[1] & 0x0ffffffc, t2 = once[2] & 0x0ffffffc, t3 = once[3] & 0x0ffffffc
        const r0 = t0 & M, r1 = (t0 >>> 22 | t1 << 10) & M, r2 = (t1 >>> 12 | t2 << 20) & M
        const r3 = t2 >>> 2 & M, r4 = (t2 >>> 24 | t3 << 8) & M, r5 = t3 >>> 14
        const q1 = 20 * r1, q2 = 20 * r2, q3 = 20 * r3, q4 = 20 * r4, q5 = 20 * r5
        let h0 = 0, h1 = 0, h2 = 0, h3 = 0, h4 = 0, h5 = 0
        function block(a, b, c, d) {
            h0 += a & M; h1 += (a >>> 22 | b << 10) & M; h2 += (b >>> 12 | c << 20) & M
            h3 += c >>> 2 & M; h4 += (c >>> 24 | d << 8) & M; h5 += d >>> 14 | 0x40000
            let d0 = h0 * r0 + h1 * q5 + h2 * q4 + h3 * q3 + h4 * q2 + h5 * q1
            let d1 = h0 * r1 + h1 * r0 + h2 * q5 + h3 * q4 + h4 * q3 + h5 * q2
            let d2 = h0 * r2 + h1 * r1 + h2 * r0 + h3 * q5 + h4 * q4 + h5 * q3
            let d3 = h0 * r3 + h1 * r2 + h2 * r1 + h3 * r0 + h4 * q5 + h5 * q4
            let d4 = h0 * r4 + h1 * r3 + h2 * r2 + h3 * r1 + h4 * r0 + h5 * q5
            let d5 = h0 * r5 + h1 * r4 + h2 * r3 + h3 * r2 + h4 * r1 + h5 * r0
            let c0 = Math.floor(d0 * S); d0 -= c0 * 4194304; d1 += c0
            c0 = Math.floor(d1 * S); d1 -= c0 * 4194304; d2 += c0
            c0 = Math.floor(d2 * S); d2 -= c0 * 4194304; d3 += c0
            c0 = Math.floor(d3 * S); d3 -= c0 * 4194304; d4 += c0
            c0 = Math.floor(d4 * S); d4 -= c0 * 4194304; d5 += c0
            c0 = Math.floor(d5 * S); d5 -= c0 * 4194304; d0 += c0 * 20
            c0 = Math.floor(d0 * S); d0 -= c0 * 4194304; d1 += c0
            h0 = d0; h1 = d1; h2 = d2; h3 = d3; h4 = d4; h5 = d5
        }
        const whole = size >>> 4 << 2
        for (let w = 0; w < whole; w += 4) block(data[w], data[w + 1], data[w + 2], data[w + 3])
        if (size & 15) {
            const last = new Uint8Array(16)
            last.set(new Uint8Array(data.buffer, whole * 4, size & 15))
            const l = new Uint32Array(last.buffer)
            block(l[0], l[1], l[2], l[3])
        }
        block(0, 0, size, 0)
        const p = (1n << 130n) - 5n
        let n = 0n
        for (const limb of [h5, h4, h3, h2, h1, h0]) n = (n << 22n) + BigInt(limb)
        n %= p
        for (let w = 0; w < 4; w++) n += BigInt(once[4 + w]) << BigInt(32 * w)
        const out = new Uint8Array(16)
        for (let i = 0; i < 16; i++) out[i] = Number(n >> BigInt(8 * i) & 255n)
        return out
    }

    // `parts` are laid end to end, so a file's bytes are copied once.
    function seal(key, number, ...parts) {
        const size = parts.reduce((n, p) => n + p.length, 0)
        const room = new Uint32Array(Math.ceil((size + 16) / 64) * 16), bytes = new Uint8Array(room.buffer)
        let at = 0
        for (const p of parts) { bytes.set(p, at); at += p.length }
        const s = start(key, number)
        stream(s, room)
        bytes.fill(0, size)
        bytes.set(tag(s, room, size), size)
        return bytes.subarray(0, size + 16)
    }

    function unseal(key, number, sealed) {
        const size = sealed.length - 16
        if (size < 0) return null
        const room = new Uint32Array(Math.ceil((size + 16) / 64) * 16), bytes = new Uint8Array(room.buffer)
        bytes.set(sealed.subarray(0, size))
        const s = start(key, number), mark = tag(s, room, size)
        let wrong = 0
        for (let i = 0; i < 16; i++) wrong |= mark[i] ^ sealed[size + i]
        if (wrong) return null
        stream(s, room)
        return bytes.subarray(0, size)
    }

    const text = new TextEncoder(), read = new TextDecoder()
    function pack(head) {
        const body = text.encode(JSON.stringify(head)), out = new Uint8Array(4 + body.length)
        new DataView(out.buffer).setUint32(0, body.length, true)
        out.set(body, 4)
        return out
    }
    function unpack(bytes) {
        const size = new DataView(bytes.buffer, bytes.byteOffset).getUint32(0, true)
        return [JSON.parse(read.decode(bytes.subarray(4, 4 + size))), bytes.subarray(4 + size)]
    }
    return { subkey, seal, unseal, pack, unpack, up: text.encode("phone > computer"), down: text.encode("computer > phone") }
})()
if (typeof module !== "undefined") module.exports = Sealed
