"""Fetch a Git pack over slow HTTPS without dropping a progressing transfer."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import random
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update


class SlowTransfer(unittest.TestCase):
    def test_fetch_outlives_the_listing_deadline(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = project / "release"
        client = project / "client"
        cert = project / "cert.pem"
        key = project / "key.pem"

        def git(repo, *args):
            return subprocess.check_output(
                ["git", "-C", repo, "-c", "core.hooksPath=/dev/null", *args], text=True
            ).strip()

        for repo in (source, client):
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")
        payload = random.Random(0).randbytes(512 * 1024)
        (source / "pack-fixture").write_bytes(payload)
        git(source, "add", "pack-fixture")
        git(source, "-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-qm", "Network fixture")

        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ed25519", "-nodes", "-subj", "/CN=127.0.0.1",
             "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert],
            capture_output=True, check=True,
        )

        class GitHTTP(BaseHTTPRequestHandler):
            def serve(self):
                url = urlsplit(self.path)
                size = int(self.headers.get("Content-Length", "0"))
                response = subprocess.check_output(
                    ["git", "http-backend"], input=self.rfile.read(size),
                    env=os.environ | {
                        "GIT_PROJECT_ROOT": str(project), "GIT_HTTP_EXPORT_ALL": "1",
                        "PATH_INFO": url.path, "QUERY_STRING": url.query,
                        "REQUEST_METHOD": self.command, "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
                        "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(size),
                    },
                )
                headers, body = response.split(b"\r\n\r\n", 1)
                self.send_response(200)
                for header in headers.decode("ascii").splitlines():
                    name, value = header.split(": ", 1)
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    for start in range(0, len(body), 32 * 1024):
                        self.wfile.write(body[start:start + 32 * 1024])
                        if len(body) > 32 * 1024:
                            time.sleep(0.12)
                except (OSError, ssl.SSLError):
                    # A deadline regression causes the client to close the connection.
                    return

            do_GET = do_POST = serve

            def log_message(self, *args):
                pass

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), GitHTTP))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        url = f"https://127.0.0.1:{server.server_port}/release/.git"

        run = update.run

        def shorten_deadline(*args, timeout=None, **kwargs):
            # Exercise real elapsed time without adding an hour to the release suite.
            return run(*args, timeout=1 if timeout is not None else None, **kwargs)

        with patch.dict(os.environ, {"GIT_SSL_CAINFO": str(cert), "no_proxy": "127.0.0.1"}):
            listed = update.transfer("ls-remote", "--", url, "HEAD", sandbox=client, local=False)
            started = time.monotonic()
            with patch.object(update, "run", side_effect=shorten_deadline):
                update.transfer("fetch", "--depth=1", "--", url, "HEAD:refs/heads/fetched",
                                sandbox=client, local=False, downloading=True)
        self.assertGreater(time.monotonic() - started, 1)
        self.assertEqual(git(client, "rev-parse", "fetched"), listed.stdout.split()[0])


if __name__ == "__main__":
    unittest.main()
