import os
import unittest
from unittest.mock import patch
from app import app, calls, DEMO_PATH, canonical_url, extract_cifra_html

KEY = "unit-test-" + "x"*40
AUTH = {"Authorization": "Bearer " + KEY}

class SecurityTests(unittest.TestCase):
    def setUp(self):
        calls.clear()
        self.client = app.test_client()
        self.env = patch.dict(os.environ, {"CIFRA_API_TOKEN":KEY, "CIFRA_LIVE_ENABLED":"0","CIFRA_ALLOWED_SONGS":""})
        self.env.start()
    def tearDown(self):
        self.env.stop()
    def test_health_and_no_auth(self):
        self.assertEqual(self.client.get("/health").status_code,200)
        self.assertEqual(self.client.get("/artist/meu-repertorio").status_code,401)
        with patch.dict(os.environ, {"CIFRA_API_TOKEN":""}):
            self.assertEqual(self.client.get("/artist/meu-repertorio",headers=AUTH).status_code,503)
    def test_demo_routes(self):
        with patch("app.requests.Session") as net:
            r=self.client.get("/artist/meu-repertorio",headers=AUTH)
            self.assertEqual(r.status_code,200)
            u=r.json["songs"][0]["url"]
            r=self.client.get("/cifra",query_string={"url":u},headers=AUTH)
            self.assertEqual(r.status_code,200)
            self.assertTrue(r.json["demo"])
            self.assertIn("C G Am F",r.json["cifra"])
            net.assert_not_called()
    def test_real_html_extraction_demo(self):
        self.assertEqual(self.client.get("/extract/demo").status_code,401)
        with patch("app.requests.Session") as net:
            result=self.client.get("/extract/demo",headers=AUTH)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json["extractor"],"html-pre")
            self.assertTrue(result.json["demo"])
            self.assertIn("Tom: C\nCapotraste: 2",result.json["cifra"])
            self.assertIn("e|--0-3-5--|",result.json["cifra"])
            self.assertNotIn("<b>",result.json["cifra"])
            self.assertNotIn("footer",result.json["cifra"])
            net.assert_not_called()
    def test_html_extraction_preserves_spacing_and_ignores_other_blocks(self):
        html="<pre>other code</pre><script><pre>C G Am F</pre></script><pre>Tom: C<br><b>C</b>    G    Am<br>linha &amp; teste</pre><pre>e|--0-2--|</pre>"
        self.assertEqual(extract_cifra_html(html),"Tom: C\nC    G    Am\nlinha & teste\n\ne|--0-2--|")
        self.assertIsNone(extract_cifra_html("<p>Not a chord block</p>"))
    def test_reject_invalid_urls_or_non_catalog(self):
        for u in ["http://www.cifraclub.com.br/a/b/","https://localhost/a/b/","https://127.0.0.1/a/b/","https://www.cifraclub.com.br.evil.example/a/b/","https://www.cifraclub.com.br@evil.example/a/b/","https://www.cifraclub.com.br:443/a/b/","https://www.cifraclub.com.br/a/b/?x=y"]:
            self.assertEqual(self.client.get("/cifra",query_string={"url":u},headers=AUTH).status_code,400,u)
        self.assertEqual(self.client.get("/cifra",query_string={"url":canonical_url("a/b")},headers=AUTH).status_code,404)
    def test_live_deny_by_default_and_authorized_only(self):
        with patch.dict(os.environ,{"CIFRA_LIVE_ENABLED":"1"}):
            with patch("app.fetch_authorized_song",return_value=("C G Am F",200)) as source:
                self.assertEqual(self.client.get("/cifra",query_string={"url":canonical_url("a/b")},headers=AUTH).status_code,404)
                source.assert_not_called()
                with patch.dict(os.environ,{"CIFRA_ALLOWED_SONGS":"a/b"}):
                    r=self.client.get("/cifra",query_string={"url":canonical_url("a/b")},headers=AUTH)
                    self.assertEqual(r.status_code,200)
                    source.assert_called_once_with("a/b")
                    self.assertFalse(r.json["demo"])
    def test_rate_limit(self):
        for _ in range(20):
            self.assertEqual(self.client.get("/artist/meu-repertorio",headers=AUTH).status_code,200)
        self.assertEqual(self.client.get("/artist/meu-repertorio",headers=AUTH).status_code,429)

if __name__ == "__main__":
    unittest.main()
