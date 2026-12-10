"""Le serveur d'import ne doit jamais servir de rebond vers un réseau interne.
Lancer : python -m unittest discover -s Gourmet/tests   (aucun accès réseau : la résolution DNS est simulée)."""
import os
import socket
import sys
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import importer  # noqa: E402


def fake_dns(mapping):
    def getaddrinfo(host, *a, **k):
        if host not in mapping:
            raise socket.gaierror("introuvable")
        fam = socket.AF_INET6 if ":" in mapping[host] else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 6, "", (mapping[host], 0))]
    return getaddrinfo


DNS = {"recettes.example": "93.184.216.34", "interne.example": "10.0.0.5", "local.example": "127.0.0.1",
       "meta.example": "169.254.169.254", "v6.example": "::1", "mapped.example": "::ffff:127.0.0.1",
       "v6public.example": "2606:2800:220:1:248:1893:25c8:1946"}


class ValidUrl(unittest.TestCase):
    def setUp(self):
        p = mock.patch("socket.getaddrinfo", fake_dns(DNS))
        p.start()
        self.addCleanup(p.stop)

    def test_adresses_publiques_acceptees(self):
        for u in ("https://recettes.example/tarte", "http://recettes.example:80/x", "https://v6public.example/"):
            self.assertTrue(importer.valid_url(u), u)

    def test_noms_vers_adresses_internes_refuses(self):
        for h in ("interne.example", "local.example", "meta.example", "v6.example", "mapped.example"):
            self.assertFalse(importer.valid_url(f"https://{h}/"), h)

    def test_formes_deja_refusees(self):
        for u in ("http://127.0.0.1/", "http://10.0.0.1/", "http://[::1]/", "https://localhost/x", "https://nas.local/x",
                  "ftp://recettes.example/", "file:///etc/passwd", "https://sans-point/", ""):
            self.assertFalse(importer.valid_url(u), u)

    def test_ports_inhabituels_refuses(self):
        for u in ("http://recettes.example:22/", "https://recettes.example:6379/", "http://recettes.example:99999/"):
            self.assertFalse(importer.valid_url(u), u)

    def test_nom_inconnu_laisse_passer(self):
        self.assertTrue(importer.valid_url("https://inconnu.example/"))


class Redirections(unittest.TestCase):
    def setUp(self):
        p = mock.patch("socket.getaddrinfo", fake_dns(DNS))
        p.start()
        self.addCleanup(p.stop)

    def test_redirection_vers_interne_refusee(self):
        h = importer._SafeRedirect()
        req = urllib.request.Request("https://recettes.example/a")
        with self.assertRaises(urllib.error.URLError):
            h.redirect_request(req, None, 302, "Found", {}, "http://meta.example/latest/meta-data/")
        with self.assertRaises(urllib.error.URLError):
            h.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1:8080/")

    def test_redirection_publique_suivie(self):
        h = importer._SafeRedirect()
        req = urllib.request.Request("https://recettes.example/a")
        nxt = h.redirect_request(req, None, 302, "Found", {}, "https://recettes.example/autre")
        self.assertEqual(nxt.full_url, "https://recettes.example/autre")

    def test_open_refuse_une_adresse_interne(self):
        for u in ("http://127.0.0.1/", "https://interne.example/", "https://meta.example/"):
            with self.assertRaises(importer.ImportProblem):
                importer._open(u)


if __name__ == "__main__":
    unittest.main()
