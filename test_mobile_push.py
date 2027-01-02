import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import mobile_push as push


class PushTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = push.Push.__new__(push.Push)
        self.service.db = self.root / "test.sqlite3"
        self.service.key = None
        self.service.accounts = Mock()
        self.user = dict(id="1", role="user", profile="example", rights={"settings":"write", "downloads":"read"})
        self.service.accounts.execute.return_value = self.user
        self.service.query("CREATE TABLE devices(id, sid, uid, profile, sub, seen)")
        self.service.query("INSERT INTO devices VALUES ('device','session','1','example','{}','{}')")
        env = patch.dict(os.environ, HC_PUSH_PERSONAL=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.file = self.root / (push.digest("example") + ".json")

    def tick(self, **groups):
        for row in self.service.query("SELECT * FROM devices"):
            self.service.process(row, groups)

    @patch("mobile_push.send", return_value=201)
    def test_baseline_permissions_and_preferences(self, send):
        self.tick(downloads={"old":"ready"}, system={"disk":"disk"})
        self.file.write_text(json.dumps({"downloads": False}))
        self.tick(downloads={"new":"ready"})
        self.file.write_text("{}")
        self.tick(downloads={"new":"ready"})
        send.assert_not_called()
        self.tick(downloads={"new":"ready", "b":"failed"})
        self.tick(downloads={"new":"ready", "b":"failed"})
        send.assert_called_once_with({}, "failed", None)
        self.user["rights"]["downloads"] = "none"
        self.tick(downloads={"b":"ready"})
        self.assertEqual(send.call_count, 1)

    @patch("mobile_push.send", side_effect=[503, 201, 410])
    def test_retry_and_cleanup(self, send):
        self.user["role"] = "admin"
        self.tick()
        self.file.write_text(json.dumps({"alerts":[{"key":"1","kind":"enabled"}]}))
        for _ in range(3):
            self.tick()
        self.assertEqual(send.call_count, 2)
        self.tick(system={"heat":"heat"})
        self.assertFalse(self.service.query("SELECT * FROM devices"))

    @patch("mobile_push.send")
    def test_logout(self, send):
        self.service.accounts.execute.return_value = None
        self.tick(system={"disk":"disk"})
        send.assert_not_called()
        self.assertFalse(self.service.query("SELECT * FROM devices"))

    def test_destinations(self):
        for host in ["localhost", "web.push.apple.com@localhost", "web.push.apple.com:8888", "web.push.apple.com.example.org"]:
            with self.assertRaises(ValueError):
                push.validate({"endpoint":"https://" + host + "/abcdefghijklm", "keys":{}})

    def test_unavailable_sensor_does_not_block_others(self):
        zones = [Mock(), Mock()]
        for zone, value in zip(zones, [None, b"86000"]):
            sensor = Mock()
            sensor.read.return_value = value
            zone.__truediv__ = Mock(return_value=sensor)
            sensor.open.return_value.__enter__ = Mock(return_value=sensor)
            sensor.open.return_value.__exit__ = Mock(return_value=False)
        with patch.object(Path, "glob", return_value=zones), patch.object(Path, "read_text", return_value=""):
            self.assertEqual(push.system_events(), {"disk":"disk", "heat":"heat"})

    def test_import_only_when_ready(self):
        item = {"hash":"x","state":"seeding","flow":{"stage":"importing"}}
        self.assertFalse(push.transfers([item]))
        item["flow"]["stage"] = "ready"
        self.assertEqual(list(push.transfers([item]).values()), ["ready"])
