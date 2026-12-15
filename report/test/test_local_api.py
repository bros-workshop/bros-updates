"""Exercise the production HTTP request shape against an isolated loopback server."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
from threading import Thread
import unittest
from urllib.request import Request, ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from transport import DeliveryDeferred, GitHubSender, NoRedirects, repository_for


class LocalApiTest(unittest.TestCase):
    def test_private_issue_and_refused_redirect(self):
        repo = repository_for("00000000-0000-4000-8000-000000000001")
        paths = []
        bodies = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                if len(paths) > 2:
                    self.send_response(307)
                    self.send_header("Location", "/redirect-target")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"full_name": repo, "private": True,
                                             "visibility": "private", "has_issues": True}).encode())

            def do_POST(self):
                paths.append(self.path)
                bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(201)
                self.end_headers()

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                class LocalOpener:
                    def open(inner_self, request, timeout):
                        prefix = "https://api.github.com"
                        self.assertTrue(request.full_url.startswith(prefix + "/repos/" + repo))
                        local = Request(f"http://127.0.0.1:{server.server_port}" + request.selector,
                                        data=request.data, headers=dict(request.header_items()))
                        return build_opener(ProxyHandler({}), NoRedirects()).open(local, timeout=timeout)

                sender = GitHubSender("github_pat_" + "s" * 25)
                sender.opener = LocalOpener()
                self.assertTrue(sender.is_private(repo))
                sender.create_issue(repo, "Bro Signal report\n")
                with self.assertRaises(DeliveryDeferred):
                    sender.is_private(repo)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(paths, [f"/repos/{repo}", f"/repos/{repo}/issues", f"/repos/{repo}"])
        self.assertEqual([body["body"] for body in bodies], ["Bro Signal report\n"])
