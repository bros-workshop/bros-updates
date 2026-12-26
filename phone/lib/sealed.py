"""Sealed messages between the phone's page and this PC.

ChaCha20-Poly1305 (RFC 8439) from the OpenSSL that Python already brings. page/sealed.js is its twin: phone browsers
keep their own encryption away from a page that isn't https, so the page carries one.

Every key comes from the 32 bytes in the code on screen, which reach the phone through its camera only:
    hello    = HChaCha20(code, 16 random bytes from the phone)
    session  = HChaCha20(hello, 16 random bytes from the PC)
    each way = HChaCha20(session, that way's name)
A message's number is its nonce, and no key ever seals two messages with one number. The phone's first is number 0 of `hello`,
the PC's answer to it number 0 of its own way, and from there both count up from 1. A number counts once, so nothing can be sent a
second time by somebody listening. An overheard hello can: it gets an answer sealed with new keys, and nothing else happens
until somebody shows they have them.
"""
import ctypes
import json
import struct

UP = b"phone > computer"
DOWN = b"computer > phone"
TAG = 16


class Broken(ValueError):
    """Not sealed with this key, or changed on the way."""


def _library():
    for name in ("libcrypto.so.4", "libcrypto.so.3", "libcrypto.so"):
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        lib.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
        lib.EVP_chacha20_poly1305.restype = ctypes.c_void_p
        lib.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
        for kind in ("Encrypt", "Decrypt"):
            getattr(lib, f"EVP_{kind}Init_ex").argtypes = [ctypes.c_void_p] * 3 + [ctypes.c_char_p] * 2
            getattr(lib, f"EVP_{kind}Update").argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                          ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int]
            getattr(lib, f"EVP_{kind}Final_ex").argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                            ctypes.POINTER(ctypes.c_int)]
        lib.EVP_CIPHER_CTX_ctrl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        return lib
    raise RuntimeError("OpenSSL's libcrypto is missing")


_lib = _library()


def _run(kind, key, nonce, body, tag=None):
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("a key is 32 bytes and a nonce 12")
    context = _lib.EVP_CIPHER_CTX_new()
    try:
        out = ctypes.create_string_buffer(len(body) + 16)
        size = ctypes.c_int()
        init, update, final = (getattr(_lib, f"EVP_{kind}{step}") for step in ("Init_ex", "Update", "Final_ex"))
        good = init(context, _lib.EVP_chacha20_poly1305(), None, key, nonce)
        good = good and update(context, out, ctypes.byref(size), body, len(body))
        if tag is not None:
            good = good and _lib.EVP_CIPHER_CTX_ctrl(context, 0x11, TAG, ctypes.create_string_buffer(tag, TAG))
        end = ctypes.c_int()
        good = good and final(context, ctypes.byref(out, size.value), ctypes.byref(end))
        if good != 1:
            raise Broken("this message isn't ours")
        if tag is not None:
            return out.raw[:len(body)]
        mark = ctypes.create_string_buffer(TAG)
        if _lib.EVP_CIPHER_CTX_ctrl(context, 0x10, TAG, mark) != 1:
            raise RuntimeError("no tag")
        return out.raw[:len(body)] + mark.raw
    finally:
        _lib.EVP_CIPHER_CTX_free(context)


def seal(key, number, body):
    return _run("Encrypt", key, struct.pack("<IQ", 0, number), bytes(body))


def unseal(key, number, body):
    if len(body) < TAG:
        raise Broken("too short")
    return _run("Decrypt", key, struct.pack("<IQ", 0, number), bytes(body[:-TAG]), bytes(body[-TAG:]))


def subkey(key, salt):
    """HChaCha20: 32 new bytes from a key and 16 bytes of salt."""
    if len(key) != 32 or len(salt) != 16:
        raise ValueError("a key is 32 bytes and a salt 16")
    x = list(struct.unpack("<16I", b"expand 32-byte k" + key + salt))

    def quarter(a, b, c, d):
        for p, q, r, turn in ((a, b, d, 16), (c, d, b, 12), (a, b, d, 8), (c, d, b, 7)):
            x[p] = (x[p] + x[q]) & 0xffffffff
            mixed = x[r] ^ x[p]
            x[r] = ((mixed << turn) | (mixed >> (32 - turn))) & 0xffffffff
    for _ in range(10):
        for column in range(4):
            quarter(column, 4 + column, 8 + column, 12 + column)
        for a, b, c, d in ((0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)):
            quarter(a, b, c, d)
    return struct.pack("<8I", *x[:4], *x[12:])


def pack(head, body=b""):
    text = json.dumps(head, ensure_ascii=False, separators=(",", ":")).encode()
    return struct.pack("<I", len(text)) + text + body


def unpack(message):
    if len(message) < 4:
        raise Broken("too short")
    size = struct.unpack_from("<I", message)[0]
    if size > len(message) - 4:
        raise Broken("cut off")
    try:
        head = json.loads(message[4:4 + size])
    except (ValueError, RecursionError) as error:
        raise Broken("not a message") from error
    if not isinstance(head, dict):
        raise Broken("not a message")
    return head, memoryview(message)[4 + size:]
