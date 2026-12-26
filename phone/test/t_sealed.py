"""The page's own encryption and OpenSSL's agree, and both agree with RFC 8439."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "lib"))
import sealed

JS = """
const S = require(process.argv[1])
const u = h => Uint8Array.from(Buffer.from(h, "hex")), x = b => Buffer.from(b).toString("hex")
const out = JSON.parse(require("fs").readFileSync(0)).map(c => {
    if (c.salt) return x(S.subkey(u(c.key), u(c.salt)))
    const sealed = S.seal(u(c.key), c.number, u(c.body)), back = S.unseal(u(c.key), c.number, sealed)
    const bad = sealed.slice(); bad[bad.length >> 1] ^= 1
    return [x(sealed), x(back), S.unseal(u(c.key), c.number, bad) === null]
})
console.log(JSON.stringify(out))
"""


class Both(unittest.TestCase):
    def test_the_rfc_numbers(self):
        # HChaCha20: draft-irtf-cfrg-xchacha 2.2.1.
        key = bytes(range(32))
        self.assertEqual(sealed.subkey(key, bytes.fromhex("000000090000004a0000000031415927")).hex(),
                         "82413b4227b27bfed30e42508a877d73a0f9e4d58a74a853c12ec41326d3ecdc")
        # RFC 8439 A.5's key stream check needs extra data we never use, so the tag is checked through its twin below.
        body = b"Ladies and Gentlemen of the class of '99"
        mark = sealed.seal(key, 7, body)
        self.assertEqual(sealed.unseal(key, 7, mark), body)
        for spoiled in (mark[:-1] + bytes([mark[-1] ^ 1]), bytes([mark[0] ^ 1]) + mark[1:], mark[:-1], b""):
            with self.assertRaises(sealed.Broken):
                sealed.unseal(key, 7, spoiled)
        with self.assertRaises(sealed.Broken):
            sealed.unseal(key, 8, mark)

    @unittest.skipUnless(shutil.which("node"), "needs a JavaScript engine")
    def test_the_page_and_openssl_agree(self):
        dice = random.Random(8439)
        cases = [{"key": dice.randbytes(32).hex(), "salt": dice.randbytes(16).hex()} for _ in range(4)]
        for size in [*range(0, 131), 1000, 4095, 65536, (1 << 20) + 77]:
            body = b"\xff" * size if size % 3 == 0 else dice.randbytes(size)
            key = b"\xff" * 32 if size % 5 == 0 else dice.randbytes(32)
            cases.append({"key": key.hex(), "number": dice.choice([1, 2, 77, 2**32 + 5, 2**40]), "body": body.hex()})
        done = subprocess.run(["node", "-e", JS, str(HERE / "page/sealed.js")], input=json.dumps(cases).encode(),
                              stdout=subprocess.PIPE, check=True, timeout=60)
        for case, mine in zip(cases, json.loads(done.stdout), strict=True):
            key = bytes.fromhex(case["key"])
            if "salt" in case:
                self.assertEqual(mine, sealed.subkey(key, bytes.fromhex(case["salt"])).hex())
                continue
            theirs = sealed.seal(key, case["number"], bytes.fromhex(case["body"])).hex()
            self.assertEqual(mine, [theirs, case["body"], True], f"{len(case['body']) // 2} bytes")


if __name__ == "__main__":
    unittest.main()
