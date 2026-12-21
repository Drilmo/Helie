"""Ordinateur partagé : sous Linux, le front refuse les connexions d'un autre compte (front.py, peer_ok).

Le contenu de /proc est inventé ; seul le dernier test lit le vrai, sous Linux."""
import http.client
import importlib.util
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["HELIE_DATA"] = tempfile.mkdtemp(prefix="helie-pairs-")  # avant l'import : front.py y range ses fichiers
_spec = importlib.util.spec_from_file_location("front_pairs", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

CLIENT, SERVER = ("127.0.0.1", 40000), ("127.0.0.1", 8765)
# Tels que les écrit une machine petit-boutiste
C4, S4 = "0100007F:9C40", "0100007F:223D"
C6, S6 = "0000000000000000FFFF00000100007F:9C40", "0000000000000000FFFF00000100007F:223D"
ME = 1000


def row(local, remote, uid, inode=4242):
    return "   1: %s %s 01 00000000:00000000 00:00000000 00000000 %5d        0 %d 1 0000000000000000 20 4 30 10 -1\n" % (
        local, remote, uid, inode)


class Parsing(unittest.TestCase):
    def check(self, tcp="", tcp6="", release="6.8.0-generic", uid=ME):
        with tempfile.TemporaryDirectory() as proc:
            os.makedirs(os.path.join(proc, "net"))
            os.makedirs(os.path.join(proc, "sys", "kernel"))
            for name, text in (("net/tcp", tcp), ("net/tcp6", tcp6), ("sys/kernel/osrelease", release)):
                if text is not None:
                    with open(os.path.join(proc, name), "w") as f:
                        f.write("  sl  local_address rem_address   st\n" + text if "net" in name else text)
            with mock.patch.object(F.os, "geteuid", return_value=uid), mock.patch.object(sys, "byteorder", "little"):
                return F.peer_ok(CLIENT, SERVER, proc)

    def test_own_account_and_root(self):
        self.assertTrue(self.check(row(C4, S4, ME)))
        self.assertTrue(self.check(row(C4, S4, 0)))

    def test_other_account(self):
        self.assertFalse(self.check(row(C4, S4, 1001)))

    def test_server_side_row_is_not_the_client(self):
        self.assertFalse(self.check(row(S4, C4, ME)))
        self.assertFalse(self.check(row(S4, C4, ME) + row(C4, S4, 1001)))

    def test_closed_socket_shows_root(self):
        self.assertFalse(self.check(row(C4, S4, 0, inode=0)))
        self.assertFalse(self.check(row(C4, S4, 0, inode=0), release="5.15.0-microsoft-standard-WSL2"))

    def test_ipv4_mapped_client(self):
        self.assertTrue(self.check(tcp6=row(C6, S6, ME)))
        self.assertFalse(self.check(tcp6=row(C6, S6, 1001)))

    def test_missing_row(self):
        self.assertFalse(self.check())
        self.assertFalse(self.check(tcp6=None))
        self.assertTrue(self.check(release="5.15.0-microsoft-standard-WSL2"))
        self.assertTrue(self.check(release="4.4.0-19041-Microsoft"))

    def test_no_proc_table(self):
        self.assertTrue(self.check(tcp=None, tcp6=None))
        self.assertFalse(self.check(tcp=None))  # une table se lit, sans la ligne du client

    def test_unreadable_table_is_refused(self):
        """Un refus de droits ou un manque passager de ressources ne vaut pas accord, sous WSL non plus."""
        def unreadable(names):
            def fake(path, *a, **kw):
                if os.path.basename(str(path)) in names:
                    raise PermissionError(13, "denied")
                return open(path, *a, **kw)
            return mock.patch.object(F, "open", fake, create=True)
        wsl = "5.15.0-microsoft-standard-WSL2"
        with unreadable(("tcp", "tcp6")):
            self.assertFalse(self.check(row(C4, S4, ME)))
            self.assertFalse(self.check(release=wsl))
        with unreadable(("tcp",)):
            self.assertFalse(self.check(release=wsl))
            self.assertTrue(self.check(tcp6=row(C6, S6, ME)))  # la table suivante répond

    def test_front_run_by_root(self):
        self.assertTrue(self.check(row(C4, S4, 0), uid=0))
        self.assertFalse(self.check(row(C4, S4, ME), uid=0))


class Served(unittest.TestCase):
    def setUp(self):
        self.server = F.ThreadingHTTPServer(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=30)
        try:
            c.request(method, path, body)
            r = c.getresponse()
            return r.status, r.getheader("X-Coord-Front"), r.getheader("X-Coord-Other"), r.read()
        finally:
            c.close()

    def test_stranger_gets_a_bare_403(self):
        with mock.patch.object(F.sys, "platform", "linux"), mock.patch.object(F, "peer_ok", return_value=False):
            for method, path, body in (("GET", "/healthz", None), ("GET", "/", None), ("GET", "/sw.js", None),
                                       ("HEAD", "/healthz", None), ("OPTIONS", "/", None),
                                       ("POST", "/langue", b"x" * 300000)):
                status, mark, other, data = self.ask(method, path, body)
                self.assertEqual((status, mark, other), (403, None, "1"), path)
                if method != "HEAD":
                    self.assertIn(F._("Access refused: this dashboard belongs to another user account on this computer.").encode(), data)
                    self.assertLess(len(data), 200)

    def test_elsewhere_than_linux_as_before(self):
        with mock.patch.object(F.sys, "platform", "darwin"), mock.patch.object(F, "peer_ok", return_value=False):
            self.assertEqual(self.ask("GET", "/healthz")[:2], (200, "1"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "lit le vrai /proc/net/tcp")
    def test_same_account_on_linux(self):
        self.assertEqual(self.ask("GET", "/healthz")[:2], (200, "1"))
        with socket.create_connection(self.server.server_address, timeout=30) as c:
            self.assertTrue(F.peer_ok(c.getsockname(), c.getpeername()))
            with mock.patch.object(F.os, "geteuid", return_value=os.geteuid() + 1):
                self.assertEqual(F.peer_ok(c.getsockname(), c.getpeername()), os.geteuid() == 0)


if __name__ == "__main__":
    unittest.main()
