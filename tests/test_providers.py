import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from boardagent import agent, providers as api


class CloudTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "private" / "providers.json"
        self.settings = api.Profiles(self.path)
        self.profile = dict(name="one", key="test-dummy-credential", model="a",
                            base="https://example.org/v1", protocol="openai")
        self.uid = self.update("save", profile=self.profile)["profiles"][0]["id"]
        self.app = Mock(providers=self.settings)
        self.app.status.return_value = {
            "inventory": {"mem_available_kib": 1048576, "mem_total_kib": 2097152,
                          "filesystems": {"/": {"free_mib": 4096}}, "private": "never-share"},
            "samples": [{"time": 1, "temp": 29}, {"time": 3, "temp": 31}]}

    def update(self, op, **params):
        return self.settings.handle(dict(op=op, revision=self.settings.public()["revision"], **params))

    def ask(self, q, **kwargs):
        return agent.ask(self.app, dict(question=q, revision=self.settings.public()["revision"], **kwargs))

    @patch("boardagent.providers.http.client.HTTPConnection")
    def test_exact_lan_gateway(self, conn):
        base = "http://192.168.1.10:8080/v1"
        data = dict(self.profile, protocol="responses", base=base)
        with self.assertRaises(api.ProviderError):
            self.update("save", profile=dict(data, _gateway={"base": base}))
        settings = self.path.with_name("gateway.json")
        settings.write_text(json.dumps(dict(base=base, actor="test-actor")), encoding="utf8")
        self.settings = api.Profiles(self.path)
        for changes in ({"base": base + "/extra"}, {"base": base.replace("8080", "8081")},
                        {"protocol": "openai"}, {"base": base.replace(".10:", ".11:")}):
            with self.assertRaises(api.ProviderError):
                self.update("models", profile=dict(data, **changes))
        conn.assert_not_called()
        response = conn.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps(dict(output=[dict(type="reasoning"),
            dict(type="message", content=[dict(type="output_text", text="OK")])])).encode()
        self.update("test", profile=data)
        _, path, body, headers = conn.return_value.request.call_args.args
        self.assertEqual(path, "/v1/responses")
        self.assertFalse(json.loads(body)["store"])
        self.assertEqual(headers["x-openai-actor-authorization"], "test-actor")
        self.assertNotIn("test-actor", str(self.update("save", profile=data)))
        settings.unlink()
        self.settings = api.Profiles(self.path)
        with self.assertRaises(api.ProviderError):
            self.update("test", profile=data)

    @patch("boardagent.providers.request")
    def test_tune(self, request):
        profile = dict(self.profile, protocol="responses")
        self.update("save", profile=profile, id=self.uid)
        rev = self.update("switch", mode="cloud", id=self.uid)["revision"]
        with self.assertRaises(api.ProviderError):
            self.update("tune", id=self.uid, model="b", effort="unlimited")
        result = self.update("tune", id=self.uid, model="b", effort="high")
        self.assertNotIn(profile["key"], str(result))
        self.assertEqual(result["profiles"][0]["effort"], "high")
        with self.assertRaises(api.Changed):
            self.settings.selection(rev)
        mode, saved = api.Profiles(self.path).selection(result["revision"])
        self.assertEqual(mode, "cloud")
        self.assertEqual(saved["key"], profile["key"])
        request.return_value = dict(output=[dict(type="message", content=[dict(type="output_text", text="OK")])])
        api.complete(saved, "test", [])
        payload = request.call_args.args[2]
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(payload["model"], "b")
        reset = self.update("tune", id=self.uid, model="c", effort="")
        api.complete(self.settings.selection(reset["revision"])[1], "test", [])
        self.assertNotIn("reasoning", request.call_args.args[2])

    def test_profiles(self):
        self.assertNotIn(self.profile["key"], json.dumps(self.settings.public()))
        self.assertEqual(self.settings.public()["mode"], "local")
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        uid = self.update("save", profile=dict(self.profile, model="b"))["profiles"][1]["id"]
        saved = self.update("switch", id=uid, mode="hybrid")
        self.assertEqual(api.Profiles(self.path).public(), saved)
        self.assertEqual(self.update("delete", id=self.uid)["active"], uid)
        self.assertEqual(self.update("delete", id=uid)["mode"], "local")

    def test_credential_scope(self):
        for base in ("http://example.org", "https://127.0.0.1", "https://example.org?a=b",
                     "https://a:b@example.org", "https://example.org/v1/chat/completions"):
            with self.assertRaises(ValueError):
                self.update("save", profile=dict(self.profile, base=base))
        for delta in (dict(base="https://example.net"), dict(protocol="anthropic")):
            with self.assertRaises(api.ProviderError):
                self.update("test", profile=dict(self.profile, key="", **delta), id=self.uid)
        self.update("switch", id=self.uid, mode="cloud")
        result = self.update("save", profile=dict(self.profile, model="new", key=""), id=self.uid)
        self.assertEqual(result["mode"], "cloud")
        self.assertEqual(result["active"], self.uid)
        self.assertEqual(self.settings.data["profiles"][self.uid]["key"], self.profile["key"])
        result = self.update("save", profile=dict(self.profile, key="different-key"), id=self.uid)
        self.assertEqual(result["mode"], "local")

    @patch("boardagent.providers.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("192.168.1.2", 443))])
    def test_no_private_dns(self, dns):
        with self.assertRaises(api.ProviderError):
            self.update("models", profile=self.profile)

    @patch("boardagent.providers.PublicHTTPS")
    def test_protocols(self, conn):
        response = conn.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"data":[{"id":"b"},{"id":"a"}]}'
        self.assertEqual(self.update("models", profile=self.profile)["models"], ["a", "b"])
        for protocol, path, key, body in (
            ("openai", "/chat/completions", "Authorization", b'{"choices":[{"message":{"content":"OK"}}]}'),
            ("anthropic", "/messages", "x-api-key", b'{"content":[{"type":"text","text":"OK"}]}')):
            response.read.return_value = body
            self.update("test", profile=dict(self.profile, protocol=protocol))
            method, url, data, headers = conn.return_value.request.call_args.args
            self.assertEqual((method, url), ("POST", "/v1"+path))
            self.assertIn(self.profile["key"], headers[key])
            self.assertNotIn(self.profile["key"], data.decode())
            self.assertEqual(json.loads(data)["model"], "a")

    @patch("boardagent.providers.PublicHTTPS")
    def test_errors_and_redirection(self, conn):
        response = conn.return_value.getresponse.return_value.__enter__.return_value
        response.read.return_value = json.dumps({"message": self.profile["key"]}).encode()
        for status in (301, 401, 429, 200):
            response.status = status
            with self.assertRaises(api.ProviderError) as result:
                self.update("models", profile=self.profile)
            self.assertNotIn(self.profile["key"], str(result.exception))
        self.assertEqual(conn.return_value.request.call_count, 4)

    @patch("boardagent.agent.plan", return_value=["memory"])
    @patch("boardagent.agent.complete")
    def test_hybrid(self, cloud, local):
        self.update("switch", id=self.uid, mode="hybrid")
        self.assertFalse(self.ask("看看内存")["cloud"])
        self.assertFalse(agent.ask(self.app, {"question": "为什么"})["cloud"])
        cloud.assert_not_called()
        cloud.side_effect = ['{"tools":["disk","trend"]}', '{"tools":["temperature"]}', '{"answer":"完成分析"}']
        result = self.ask("这够用吗", previous=["memory"], turns=[dict(user="旧问题", assistant="旧回答")])
        self.assertTrue(result["cloud"])
        self.assertEqual(result["tools"], ["memory", "disk", "trend", "temperature"])
        context = str(cloud.call_args.args[-1])
        for value in ("1.00", "4.00", "29~31", "31 °C", "旧回答"):
            self.assertIn(value, context)
        self.assertNotIn("never-share", context)
        self.assertEqual(cloud.call_count, 3)

    @patch("boardagent.agent.complete", return_value='{"answer":"最近有警告"}')
    def test_report_analysis(self, cloud):
        self.update("switch", id=self.uid, mode="hybrid")
        self.app.listing.return_value = [dict(kind="health", run_id="x", utc="2026-01-01",
                                             verdict="WARN", reason="容量告警")]
        self.app.get.return_value = {"checks": {"存储": ["WARN", "private-detail"]}}
        report = self.ask("请分析上次体检报告")
        self.assertIn("存储 WARN", report["evidence"]["history"])
        self.assertNotIn("private-detail", str(cloud.call_args.args))

    @patch("boardagent.agent.complete")
    def test_switch_during_conversation(self, cloud):
        rev = self.update("switch", id=self.uid, mode="cloud")["revision"]
        def switch(*args, **kwargs):
            self.update("switch", mode="local")
            return '{"tools":["disk"]}'
        cloud.side_effect = switch
        with self.assertRaises(api.Changed):
            self.ask("内存")
        with self.assertRaises(api.Changed):
            agent.ask(self.app, dict(question="继续", revision=rev))
        self.assertEqual(cloud.call_count, 1)

    @patch("boardagent.agent.plan", return_value=["temperature"])
    @patch("boardagent.agent.complete")
    def test_fallback_and_guards(self, cloud, local):
        self.update("switch", id=self.uid, mode="cloud")
        for q in ("执行命令", "重启", "体检", "和上次对比"):
            self.assertFalse(self.ask(q)["cloud"])
        cloud.assert_not_called()
        cloud.side_effect = ['{"tools":["shell"]}', 'invalid', api.ProviderError("timeout")]
        for _ in range(3):
            result = self.ask("温度")
            self.assertIn("31", result["answer"])
            self.assertTrue(result["fallback"])
        self.app.examine.assert_not_called()
