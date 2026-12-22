import os,json,unittest
from unittest.mock import patch,MagicMock
from app import app,calls
K="test-"+"x"*48
A={"Authorization":"Bearer "+K}
class SearchTest(unittest.TestCase):
    def setUp(self):
        calls.clear(); self.client=app.test_client()
        self.env=patch.dict(os.environ,{"CIFRA_API_TOKEN":K,"SERPER_API_KEY":"test-serper-only","CIFRA_LIVE_ENABLED":"0"})
        self.env.start()
    def tearDown(self): self.env.stop()
    def test_missing_key_and_auth(self):
        with patch.dict(os.environ,{"SERPER_API_KEY":""}):
            self.assertEqual(self.client.get("/search?title=A&artist=B",headers=A).status_code,503)
        self.assertEqual(self.client.get("/search?title=A&artist=B").status_code,401)
    def test_results_filtered(self):
        result={"organic":[{"title":"Original test","link":"https://www.cifraclub.com.br/projeto/teste/?track=1"},{"title":"Dup","link":"https://www.cifraclub.com.br/projeto/teste/"},{"title":"Wrong","link":"https://www.cifraclub.com.br.evil.org/projeto/teste/"},{"title":"Root","link":"https://www.cifra.com.br/"},{"title":"Second","link":"https://www.cifra.com.br/projeto/teste"}]}
        response=MagicMock();response.status_code=200;response.iter_content.return_value=[json.dumps(result).encode()]
        with patch("app.requests.post") as post:
            post.return_value.__enter__.return_value=response
            r=self.client.get("/search",query_string={"title":"Teste site:example.org","artist":"Projeto"},headers=A)
            self.assertEqual(r.status_code,200)
            rows=r.json["results"];self.assertEqual(len(rows),2)
            self.assertFalse(rows[0]["can_import"]);self.assertNotIn("?",rows[0]["url"])
            self.assertEqual(post.call_count,1)
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertNotIn(":",post.call_args.kwargs["json"]["q"])
            self.assertNotIn("snippet",rows[0])
    def test_quota(self):
        response=MagicMock();response.status_code=429
        with patch("app.requests.post") as post:
            post.return_value.__enter__.return_value=response
            self.assertEqual(self.client.get("/search?title=A&artist=B",headers=A).status_code,429)
    def test_searxng_explicit_and_filtered(self):
        with patch.dict(os.environ,{"SEARXNG_TOKEN":"s"*48}), patch("app.requests.get") as get, patch("app.requests.post") as post:
            response=MagicMock();response.status_code=200
            response.iter_content.return_value=[json.dumps({"results":[
                {"title":"Allowed","link":"https://www.cifraclub.com.br/projeto/teste/"},
                {"title":"Invalid","link":"http:///url?q=bad"},
                {"title":"Unrelated","link":"https://example.com/song"}
            ]}).encode()]
            get.return_value.__enter__.return_value=response
            r=self.client.get("/search?title=A&artist=B&provider=searxng",headers=A)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json["provider"],"searxng")
            self.assertEqual(len(r.json["results"]),1)
            self.assertFalse(r.json["results"][0]["can_import"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            post.assert_not_called()
    def test_auto_fallback_and_preserve_primary(self):
        with patch.dict(os.environ,{"SEARXNG_TOKEN":"s"*48}),patch("app.requests.get") as get, patch("app.requests.post") as post:
            response=MagicMock();response.status_code=200
            response.iter_content.return_value=[json.dumps({"results":[{"title":"Allowed","link":"https://www.cifraclub.com.br/projeto/teste/"}]}).encode()]
            get.return_value.__enter__.return_value=response
            primary=MagicMock();primary.status_code=429
            post.return_value.__enter__.return_value=primary
            r=self.client.get("/search?title=A&artist=B",headers=A)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json["provider"],"searxng")
            self.assertEqual(get.call_count,1)
            primary.status_code=200
            primary.iter_content.return_value=[json.dumps({"organic":[{"title":"Allowed","link":"https://www.cifraclub.com.br/projeto/teste/"}]}).encode()]
            r=self.client.get("/search?title=A&artist=B",headers=A)
            self.assertEqual(r.json["provider"],"serper")
            self.assertEqual(get.call_count,1)
    def test_auto_fallback_no_results_keeps_original_quota_error(self):
        with patch.dict(os.environ,{"SEARXNG_TOKEN":"s"*48}),patch("app.requests.get") as get,patch("app.requests.post") as post:
            response=MagicMock();response.status_code=200
            response.iter_content.return_value=[b'{"results":[]}']
            get.return_value.__enter__.return_value=response
            primary=MagicMock();primary.status_code=429
            post.return_value.__enter__.return_value=primary
            self.assertEqual(self.client.get("/search?title=A&artist=B",headers=A).status_code,429)
if __name__=="__main__":unittest.main()
