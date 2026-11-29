import contextlib
import io
import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import workflow as w

SPACE1 = "58BA5709-01A8-43DE-A381-7F867AD3040C"
OTHER = "724B1673-695B-45E2-8856-2299B8A2D3C2"

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = {"session_glob": str(self.root/"session-*.json")}
        (self.root/"spaces.json").write_text(json.dumps([{"id": SPACE1, "name": "SPACE1"}, {"id": OTHER, "name": "Personal"}]))
        self.write(SPACE1, [
            {"id": "a", "name": "PRICEBOOK", "title": "不同標題", "url": "https://example.com/a"},
            {"id": "b", "title": "pricebook", "url": "https://example.com/b"},
            {"id": "folder", "folder": True, "url": "https://example.com"},
            {"id": "a", "name": "重複", "url": "https://example.com/a"},
            {"id": "empty"}])
        self.write(OTHER, [{"id": "a", "name": "中文測試", "url": "https://example.org"}])

    def write(self, space, rows):
        (self.root/f"session-{space}.json").write_text(json.dumps({"tabs": rows}))

    def payload(self):
        return json.loads(w.search(self.cfg, "pricebook")["items"][0]["arg"])

    def test_all_sessions_and_dedup(self):
        rows, warnings = w.read_tabs(self.cfg)
        self.assertEqual(len(rows), 3)
        self.assertFalse(warnings)

    def test_sidebar_rank_and_case(self):
        items = w.search(self.cfg, "PriceBook")["items"]
        self.assertEqual([x["title"] for x in items], ["PRICEBOOK", "pricebook"])
        self.assertTrue(items[0]["valid"])

    def test_unmapped_copy_and_unicode(self):
        item = w.search(self.cfg, "中文")["items"][0]
        self.assertTrue(item["valid"])
        self.assertTrue(item["mods"]["ctrl"]["valid"])
        payload = json.loads(item["mods"]["ctrl"]["arg"])
        with patch("workflow.subprocess.run") as run:
            w.act(self.cfg, payload)
            self.assertEqual(run.call_args.kwargs["input"], "https://example.org")
            self.assertEqual(run.call_args.args[0], ["/usr/bin/pbcopy"])

    def test_corrupt_session(self):
        (self.root/"session-00000000-0000-0000-0000-000000000000.json").write_text("{")
        with contextlib.redirect_stderr(io.StringIO()):
            items = w.search(self.cfg, "")["items"]
        self.assertIn("Skipped 1", items[-1]["title"])

    def test_order_and_safe_javascript(self):
        calls = []
        with patch("workflow.executable", return_value="/fake/yab"), patch("workflow.switch_space", side_effect=lambda *args: calls.append(("switch", args))), patch("workflow.focus_tab", side_effect=lambda *args: calls.append(("focus", args)) or True), patch("workflow.subprocess.run", side_effect=lambda command, **kwargs: calls.append(("activate", command))):
            w.act(self.cfg, self.payload())
        self.assertEqual(calls, [("switch", ("/fake/yab", SPACE1)), ("focus", ("/fake/yab", "a")), ("activate", ["/usr/bin/open", "-a", "/Applications/Yab.app"])])
        with patch("workflow.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
            tab_id = 'x"); evil(); //'
            w.focus_tab("/fake/yab", tab_id)
            self.assertEqual(run.call_args.args[0][2], "return tab(" + json.dumps(tab_id) + ").show()")

    def test_switch_failure_stops_focus(self):
        with patch("workflow.executable", return_value="/fake/yab"), patch("workflow.switch_space", side_effect=RuntimeError("切換失敗")), patch("workflow.focus_tab") as focus:
            with self.assertRaises(RuntimeError):
                w.act(self.cfg, self.payload())
            focus.assert_not_called()

    def test_stale_tab(self):
        payload = self.payload()
        payload["id"] = "gone"
        with self.assertRaises(ValueError):
            w.act(self.cfg, payload)

    def test_native_switch_and_verify(self):
        client = MagicMock()
        client.call.side_effect = [
            {"activeSpaceId": SPACE1, "spaces": [{"id": OTHER}]},
            {"status": "done"}, {"activeSpaceId": OTHER}]
        with patch("workflow.YabMCP") as cls:
            cls.return_value.__enter__.return_value = client
            w.switch_space("/fake/yab", OTHER)
        self.assertEqual(client.call.call_args_list[1].args[0], "native_apply")
        self.assertEqual(client.call.call_args_list[1].args[1]["target"], {"kind": "space", "id": OTHER})

    def test_native_switch_must_be_confirmed(self):
        client = MagicMock()
        client.call.return_value = {"activeSpaceId": SPACE1, "spaces": [{"id": OTHER}]}
        with patch("workflow.YabMCP") as cls, patch("workflow.time.sleep"):
            cls.return_value.__enter__.return_value = client
            with self.assertRaises(RuntimeError):
                w.switch_space("/fake/yab", OTHER)

    def test_focus_retries_only_missing_tab(self):
        with patch("workflow.subprocess.run", side_effect=[
            subprocess.CompletedProcess([], 1, "", "no tab"),
            subprocess.CompletedProcess([], 0, "", "")]) as run, patch("workflow.time.sleep"):
            self.assertTrue(w.focus_tab("/fake/yab", "a"))
            self.assertEqual(run.call_count, 2)
        with patch("workflow.subprocess.run", return_value=subprocess.CompletedProcess([], 3, "", "needs approval")) as run:
            with self.assertRaises(RuntimeError):
                w.focus_tab("/fake/yab", "a")
            self.assertEqual(run.call_count, 1)

    def test_dry_run_without_side_effects(self):
        item = w.search(self.cfg, "中文")["items"][0]
        with patch("workflow.executable", return_value="/fake/yab"), patch("workflow.YabMCP") as mcp, patch("workflow.subprocess.run") as run:
            plan = w.act(self.cfg, json.loads(item["arg"]), dry_run=True)
            self.assertEqual(plan["switch"]["target"]["id"], OTHER)
            mcp.assert_not_called()
            run.assert_not_called()

    def test_space_names_follow_yab(self):
        self.cfg["spaces"] = {SPACE1: {"name": "舊名稱不應使用"}}
        (self.root/"spaces.json").write_text(json.dumps([{"id": SPACE1.lower(), "name": "新名稱"}]))
        self.assertTrue(w.search(self.cfg, "pricebook")["items"][0]["subtitle"].startswith("新名稱-tab:"))
        (self.root/"spaces.json").write_text("{")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(w.search(self.cfg, "pricebook")["items"][0]["subtitle"].startswith(SPACE1 + "-tab:"))
        (self.root/"spaces.json").unlink()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(w.read_space_labels(self.cfg), {})

    def test_no_match(self):
        self.assertFalse(w.search(self.cfg, "不存在")["items"][0]["valid"])

    def test_kept_tabs_in_folder_preserve_name_and_id(self):
        tab_id = "92B35358-DA97-4DEB-BA16-4FD6D7B65586"
        self.write(SPACE1, [{"id": tab_id,
                          "name": "Seismic - Fusion and Ceph Office Hours",
                          "title": "Fusion and Ceph Office Hours",
                          "folder": "572ECB25-8F50-4E12-8C5B-1A6DF5C0971D",
                          "kept": True, "url": "https://example.seismic.com"}])
        item = w.search(self.cfg, "seismic")["items"][0]
        self.assertEqual(item["title"], "Seismic - Fusion and Ceph Office Hours")
        self.assertEqual(item["subtitle"], "SPACE1-kept: https://example.seismic.com")
        payload = json.loads(item["arg"])
        self.assertEqual((payload["space"], payload["id"]), (SPACE1, tab_id))
        with patch("workflow.executable", return_value="/fake/yab"):
            self.assertIn(tab_id, w.act(self.cfg, payload, dry_run=True)["focus_command"][2])

    def test_search_only_visible_title(self):
        self.write(SPACE1, [
            {"id": "name", "name": "Seismic Sales", "title": "其他", "url": "https://example.com"},
            {"id": "title", "title": "Seismic", "url": "https://example.com"},
            {"id": "url", "title": "Announcement", "url": "https://example.seismic.com"},
            {"id": "hidden", "name": "自訂名稱", "title": "Seismic", "homeTitle": "Seismic", "url": "https://example.com"},
            {"id": "unnamed", "url": "https://example.seismic.com"}])
        items = w.search(self.cfg, "SEISMIC")["items"]
        self.assertEqual([item["title"] for item in items], ["Seismic", "Seismic Sales"])
        items = w.search(self.cfg, "sales seismic")["items"]
        self.assertEqual([item["title"] for item in items], ["Seismic Sales"])

    def test_load_config_env_overrides(self):
        cfg = w.load_config(
            path=self.root / "missing.json",
            env={
                "session_glob": "/tmp/custom-*.json",
                "yab_path": "/usr/local/bin/yab",
                "app_path": "/Applications/YabBeta.app",
                "max_results": "250",
            },
        )
        self.assertEqual(cfg["session_glob"], "/tmp/custom-*.json")
        self.assertEqual(cfg["yab_path"], "/usr/local/bin/yab")
        self.assertEqual(cfg["app_path"], "/Applications/YabBeta.app")
        self.assertEqual(cfg["max_results"], 250)

    def test_ui_load_action_all_and_single_space(self):
        orphan_space = "00000000-0000-0000-0000-000000000A11"
        self.write(SPACE1, [
            {"id": "p1", "name": "Pinned Tab", "pin": True, "url": "https://www.pin.example.com"},
            {"id": "t1", "title": "Normal Tab", "url": "https://tab.example.com"},
        ])
        self.write(orphan_space, [
            {"id": "g1", "name": "Orphan Calendar", "pin": True, "url": "https://www.calendar.google.com"},
        ])
        icons_dir = self.root / "icons"
        icons_dir.mkdir()
        pin_icon = icons_dir / "pin.example.com.png"
        pin_icon.write_bytes(b"\x89PNG\r\n\x1a\n")
        action_all = w.ui_load_action(self.cfg, "ALL")
        rows_all = action_all["update"]["ids"]["tabs"]["data"]["src"]
        by_title = {r["title.text"]: r for r in rows_all}
        self.assertNotIn("Orphan Calendar", by_title)
        self.assertNotIn("status_badge.text", by_title["Pinned Tab"])
        self.assertEqual(by_title["Pinned Tab"]["space_badge.text"], "SPACE1")
        self.assertEqual(by_title["Pinned Tab"]["status_icon.image"], {"type": "symbol", "src": "pin.fill"})
        self.assertEqual(by_title["Pinned Tab"]["row_icon.image"], {"type": "file", "src": str(pin_icon)})
        self.assertEqual(by_title["Normal Tab"]["status_icon.image"], {"type": "symbol", "src": "globe"})
        self.assertEqual(by_title["Normal Tab"]["row_icon.image"], {"type": "symbol", "src": "safari"})
        picker_items = action_all["update"]["ids"]["space_picker"]["items"]
        self.assertEqual([i["value"] for i in picker_items], ["ALL", SPACE1, OTHER])
        self.assertEqual([i["text"] for i in picker_items], ["All Spaces  ⌃0", "SPACE1  ⌃1", "Personal  ⌃2"])

        action_by_idx = w.ui_load_action(self.cfg, "INDEX:2", "ALL")
        self.assertEqual(action_by_idx["update"]["ids"]["space_picker"]["selected"], OTHER)

        action_single = w.ui_load_action(self.cfg, OTHER)
        rows_single = action_single["update"]["ids"]["tabs"]["data"]["src"]
        self.assertEqual(len(rows_single), 1)
        self.assertEqual(rows_single[0]["title.text"], "中文測試")
        self.assertEqual(rows_single[0]["space_badge.text"], "")
        self.assertEqual(action_single["update"]["ids"]["space_picker"]["selected"], OTHER)

        action_pinned = w.ui_load_action(self.cfg, "ALL", "pinned")
        rows_pinned = action_pinned["update"]["ids"]["tabs"]["data"]["src"]
        self.assertEqual([r["title.text"] for r in rows_pinned], ["Pinned Tab"])
        self.assertEqual(action_pinned["update"]["ids"]["type_picker"]["selected"], "pinned")

        action_tab = w.ui_load_action(self.cfg, SPACE1, "tab")
        rows_tab = action_tab["update"]["ids"]["tabs"]["data"]["src"]
        self.assertEqual([r["title.text"] for r in rows_tab], ["Normal Tab"])
        self.assertEqual(action_tab["update"]["ids"]["type_picker"]["selected"], "tab")

    def test_ui_sort_modes_and_cycle(self):
        self.write(SPACE1, [
            {"id": "t1", "name": "Zebra", "url": "https://z.example.com", "seen": 300.0},
            {"id": "p1", "name": "Alpha", "pin": True, "url": "https://a.example.com", "seen": 100.0},
            {"id": "p2", "name": "Beta", "pin": True, "url": "https://b.example.com", "seen": 200.0},
        ])
        self.write(OTHER, [
            {"id": "o1", "name": "Middle", "url": "https://m.example.com", "seen": 400.0},
        ])
        titles = lambda mode, cur="recent_desc": [
            r["title.text"]
            for r in w.ui_load_action(self.cfg, "ALL", "ALL", mode, cur)["update"]["ids"]["tabs"]["data"]["src"]
        ]
        self.assertEqual(titles("recent_desc"), ["Middle", "Zebra", "Beta", "Alpha"])
        self.assertEqual(titles("recent_asc"), ["Alpha", "Beta", "Zebra", "Middle"])
        self.assertEqual(titles("title_asc"), ["Alpha", "Beta", "Middle", "Zebra"])
        self.assertEqual(titles("title_desc"), ["Zebra", "Middle", "Beta", "Alpha"])

        cycled = w.ui_load_action(self.cfg, "ALL", "ALL", "NEXT", "recent_asc")
        self.assertEqual(cycled["variables"]["sort_mode"], "title_asc")
        self.assertEqual(cycled["update"]["ids"]["sort_picker"]["selected"], "title_asc")

    def test_ui_focus_action_success_and_error(self):
        with patch("workflow.act") as act_mock:
            res = w.ui_focus_action(self.cfg, SPACE1, "a", "PRICEBOOK", "SPACE1")
            self.assertEqual(res, {"finish": {}})
            act_mock.assert_called_once_with(self.cfg, {"action": "focus", "space": SPACE1, "id": "a"})

        with contextlib.redirect_stderr(io.StringIO()):
            with patch("workflow.act", side_effect=RuntimeError("Yab 等待授權")):
                err = w.ui_focus_action(self.cfg, SPACE1, "a", "PRICEBOOK", "SPACE1")
                self.assertIn("Yab 等待授權", err["update"]["ids"]["status_label"]["text"])
                self.assertEqual(err["update"]["ids"]["status_label"]["colour"], "systemRedColor")
                self.assertNotIn("finish", err)

    def test_plist(self):
        p = plistlib.loads((w.ROOT/"info.plist").read_bytes())
        uis = [obj for obj in p["objects"]
               if obj["type"] == "alfred.workflow.userinterface.alfredui"
               and obj["config"].get("path") == "yabtabs.alfredui"]
        self.assertTrue(uis, "缺少 Alfred UI 物件")
        ui_uid = uis[0]["uid"]
        self.assertEqual(uis[0]["config"]["launchmode"], 0)
        triggers = [obj for obj in p["objects"]
                    if obj["type"] in ("alfred.workflow.trigger.hotkey", "alfred.workflow.input.keyword")]
        self.assertEqual(len(triggers), 2, "應同時具備 Hotkey 與 Keyword 入口")
        for trig in triggers:
            links = p.get("connections", {}).get(trig["uid"], [])
            self.assertTrue(any(link["destinationuid"] == ui_uid for link in links),
                            f"入口 {trig['uid']} 必須連接至 Alfred UI")
        vars_defined = {item["variable"] for item in p.get("userconfigurationconfig", [])}
        self.assertEqual(vars_defined, {"default_sort"})

if __name__ == "__main__":
    unittest.main()
