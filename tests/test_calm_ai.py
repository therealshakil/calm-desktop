#!/usr/bin/env python3
"""Unit tests for calm-ai.py and calm-ai-hook.py (stdlib only)."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load_mod(name, filename):
    spec = importlib.util.spec_from_file_location(name, str(REPO / filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


calm_ai = load_mod("calm_ai", "calm-ai.py")
calm_hook = load_mod("calm_ai_hook", "calm-ai-hook.py")
calm_setup = load_mod("calm_ai_setup", "calm-ai-setup.py")
codex_setup = load_mod("codex_setup", "codex-setup.py")


class FakeResp:
    def __init__(self, body, headers=None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class CalmAITests(unittest.TestCase):
    def test_claude_limits_states_and_post_reset(self):
        now = 1_766_000_000.0
        limits = {
            "updated_at": now - 7200,  # 2h ago -> stale meta
            "rate_limits": {
                "five_hour": {"used_percentage": 100.0, "resets_at": now + 1800},
                "seven_day": {"used_percentage": 39.0, "resets_at": now + 86400},
            },
        }
        p = calm_ai.build_claude_provider(limits, None, now)
        self.assertEqual(p["meta"], "2h ago")
        self.assertFalse(p["meta_strong"])
        self.assertEqual(p["rows"][0]["tone"], "strong")
        self.assertTrue(p["rows"][0]["val"].startswith("paused"))
        self.assertEqual(p["rows"][1]["tone"], "normal")
        self.assertTrue(p["rows"][1]["val"].startswith("61%"))

        # Pie fields: remaining %, window, state.
        self.assertEqual(p["rows"][0]["state"], "paused")
        self.assertEqual(p["rows"][0]["rem"], 0)
        self.assertEqual(p["rows"][0]["window"], "5h")
        self.assertEqual(p["rows"][1]["state"], "normal")
        self.assertEqual(p["rows"][1]["rem"], 61)
        self.assertEqual(p["rows"][1]["window"], "week")

        # Post-reset window must print "reset · next turn" in dim ink, never 100%.
        reset_limits = {
            "updated_at": now - 21600,
            "rate_limits": {
                "five_hour": {"used_percentage": 85.0, "resets_at": now - 60},
            },
        }
        p2 = calm_ai.build_claude_provider(reset_limits, None, now)
        self.assertEqual(p2["rows"][0]["val"], "reset · next turn")
        self.assertEqual(p2["rows"][0]["tone"], "dim")
        self.assertEqual(p2["rows"][0]["state"], "refilled")
        self.assertIsNone(p2["rows"][0]["rem"])
        self.assertEqual(p2["rows"][0]["reset"], "next turn")

    def test_run_out_only_when_it_beats_the_refill(self):
        now = 1_766_000_400.0
        hour, day = 3600, 86400
        # 5-hour: 80% gone in 2 h leaves 30 min; 40% gone in 4 h lasts.
        self.assertEqual(calm_ai.run_out("5h", 80.0, now + 3 * hour, now, now), now + 1800)
        self.assertIsNone(calm_ai.run_out("5h", 40.0, now + hour, now, now))
        # Too early to call, empty, untouched, no reset time, or already past: say nothing.
        self.assertIsNone(calm_ai.run_out("5h", 20.0, now + 5 * hour - 600, now, now))
        self.assertIsNone(calm_ai.run_out("5h", 100.0, now + hour, now, now))
        self.assertIsNone(calm_ai.run_out("5h", 0.0, now + hour, now, now))
        self.assertIsNone(calm_ai.run_out("5h", 80.0, None, now, now))
        self.assertIsNone(calm_ai.run_out("5h", 80.0, now + 3 * hour, now, now + hour))
        # Weekly: the last 24 hours when saved, the window's average until then.
        reset = now + 2 * day
        self.assertIsNone(calm_ai.run_out("week", 60.0, reset, now, now))
        busy = [[now - 25 * hour, 20.0, reset]]
        self.assertEqual(calm_ai.run_out("week", 60.0, reset, now, now, busy), now + day)
        idle = [[now - 25 * hour, 60.0, reset]]
        self.assertIsNone(calm_ai.run_out("week", 60.0, reset, now, now, idle))
        last_week = [[now - 25 * hour, 20.0, reset - 7 * day]]
        self.assertIsNone(calm_ai.run_out("week", 60.0, reset, now, now, last_week))

        limits = {"updated_at": now, "rate_limits": {
            "five_hour": {"used_percentage": 80.0, "resets_at": now + 3 * hour}}}
        row = calm_ai.build_claude_provider(limits, None, now)["rows"][0]
        self.assertTrue(row["out"].startswith("out ~"))

    def test_readings_keep_changes_and_one_from_before_the_day(self):
        now, day = 1_766_000_000.0, 86400
        reset = now + day
        old = {"claude": [[now - 3 * day, 5.0, reset], [now - 2 * day, 10.0, reset], [now - 60, 30.0, reset]]}
        same = calm_ai.record_readings(old, {"claude": [now, 30.0, reset]})
        self.assertEqual(same["claude"], old["claude"][1:])
        more = calm_ai.record_readings(old, {"claude": [now, 31.0, reset]})
        self.assertEqual(more["claude"][-1], [now, 31.0, reset])
        self.assertEqual(calm_ai.record_readings({"claude": "junk"}, {}), {"claude": []})
        self.assertEqual(calm_ai.weekly_readings({}, {}), {})

    def test_agy_hides_untouched_3p_and_keeps_local_error_dim(self):
        now = 1_766_000_000.0
        payload = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {"window": "5h", "remaining_fraction": 0.94, "reset_time": "2026-12-19T16:05:21Z"},
                                {"window": "weekly", "remaining_fraction": 0.82, "reset_time": "2026-12-23T10:48:33Z"},
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {"window": "5h", "remaining_fraction": 1.0},
                                {"window": "weekly", "remaining_fraction": 1.0},
                            ],
                        },
                    ]
                }
            }
        }
        p = calm_ai.build_agy_provider({"payload": payload, "updated_at": now}, None, now)
        self.assertEqual([r["label"] for r in p["rows"]], ["5-hour", "Weekly"])
        self.assertEqual([r["window"] for r in p["rows"]], ["5h", "week"])
        self.assertEqual([r["rem"] for r in p["rows"]], [94, 82])
        self.assertEqual([r["pool"] for r in p["rows"]], [None, None])

        # A window that refilled since the cached reading shows refilled, never the stale figure.
        later = calm_ai.parse_timestamp("2026-12-19T16:05:21Z") + 60
        p_later = calm_ai.build_agy_provider({"payload": payload, "updated_at": now}, None, later)
        self.assertEqual(p_later["rows"][0]["state"], "refilled")
        self.assertIsNone(p_later["rows"][0]["rem"])
        self.assertEqual(p_later["rows"][1]["rem"], 82)
        self.assertIsNone(p["meta"])

        # Local check error stays dim unavailable, never Outage.
        p_err = calm_ai.build_agy_provider({"local_error": "unavailable"}, None, now)
        self.assertEqual(p_err["meta"], "unavailable")
        self.assertFalse(p_err["meta_strong"])
        st = calm_ai.build_state({"agy": {"local_error": "unavailable"}}, {}, [], {"claude": False, "agy": True}, now)
        self.assertEqual(st["bar_state"], "offline")
        self.assertNotIn("bar_clay", st)

    def test_bar_precedence_and_monochrome(self):
        now = 1_766_000_000.0
        claude_ok = {
            "updated_at": now,
            "rate_limits": {"five_hour": {"used_percentage": 20.0, "resets_at": now + 3600}},
        }
        waiting_sess = [{"tool": "claude", "proj": "calm", "state": "waiting", "waiting": True}]

        # Waiting session with healthy limits keeps bar steady.
        st_wait = calm_ai.build_state({}, claude_ok, waiting_sess, {"claude": True, "agy": False}, now)
        self.assertEqual(st_wait["bar_state"], "steady")
        self.assertNotIn("bar_clay", st_wait)

        # Low overrides steady.
        claude_low = {
            "updated_at": now,
            "rate_limits": {"five_hour": {"used_percentage": 90.0, "resets_at": now + 3600}},
        }
        st_low = calm_ai.build_state({}, claude_low, waiting_sess, {"claude": True, "agy": False}, now)
        self.assertEqual(st_low["bar_state"], "low")
        self.assertNotIn("bar_clay", st_low)
        self.assertNotIn("clay", json.dumps(st_low))

        # Confirmed outage overrides low.
        st_out = calm_ai.build_state(
            {"status": {"claude_outage": "Elevated errors"}},
            claude_low,
            waiting_sess,
            {"claude": True, "agy": False},
            now,
        )
        self.assertEqual(st_out["bar_state"], "outage")
        self.assertTrue(st_out["providers"][0]["meta_strong"])
        self.assertNotIn("bar_clay", st_out)
        self.assertNotIn("clay", json.dumps(st_out))

        # No detected tools -> calm empty state.
        st_empty = calm_ai.build_state({}, {}, [], {"claude": False, "agy": False}, now)
        self.assertEqual(st_empty["bar_state"], "offline")
        self.assertNotIn("bar_clay", st_empty)
        self.assertIsNotNone(st_empty["empty"])

    def test_conditional_http_304_and_offline(self):
        calls = []

        def ok_open(req, timeout=8):
            calls.append(dict(req.header_items()))
            if len(calls) == 1:
                body = json.dumps({"status": {"indicator": "none"}, "incidents": []}).encode()
                return FakeResp(body, {"ETag": 'W/"abc"'})
            raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, None)

        res1, p1, m1 = calm_ai.fetch_json_conditional("https://example.test/s.json", {}, urlopen_fn=ok_open)
        self.assertEqual(res1, "ok")
        self.assertEqual(m1["etag"], 'W/"abc"')
        self.assertIsNone(calm_ai.parse_claude_status(p1))

        res2, p2, m2 = calm_ai.fetch_json_conditional("https://example.test/s.json", m1, urlopen_fn=ok_open)
        self.assertEqual(res2, "not_modified")
        self.assertIsNone(p2)
        self.assertEqual(calls[1].get("If-none-match"), 'W/"abc"')

        def fail_open(req, timeout=8):
            raise urllib.error.URLError("offline")

        cache = {"status": {"claude_outage": None}}
        calm_ai.poll_status_feeds(cache, {"claude": True, "agy": False}, 1000.0, urlopen_fn=fail_open)
        self.assertTrue(cache["status"]["offline"])

    def test_claude_status_shows_only_claude_code_and_api(self):
        components = [
            {"name": "claude.ai", "status": "degraded_performance"},
            {"name": "Claude Code", "status": "operational"},
            {"name": "Claude API (api.anthropic.com)", "status": "operational"},
        ]
        payload = {
            "status": {"indicator": "minor", "description": "Partially Degraded Service"},
            "incidents": [{
                "name": "Some users unable to sign in with Apple on the Claude iOS app",
                "status": "investigating",
                "components": [{"name": "claude.ai"}],
            }],
            "components": components,
        }
        self.assertIsNone(calm_ai.parse_claude_status(payload))
        payload["incidents"].append({
            "name": "Elevated errors on Claude Code",
            "status": "identified",
            "components": [{"name": "Claude Code"}],
        })
        self.assertEqual(calm_ai.parse_claude_status(payload), "Elevated errors on Claude Code")
        payload["incidents"] = []
        components[2]["status"] = "partial_outage"
        self.assertEqual(calm_ai.parse_claude_status(payload), "Claude API (api.anthropic.com) is degraded.")

    def test_google_incident_filtering(self):
        payload = [
            {"end": "2026-12-01T00:00:00Z", "affected_products": [{"title": "Vertex Gemini API"}], "external_desc": "Old"},
            {"affected_products": [{"title": "Cloud Spanner"}], "external_desc": "Unrelated"},
        ]
        self.assertIsNone(calm_ai.parse_google_incidents(payload, ("gemini", "vertex")))
        payload.append({"affected_products": [{"title": "Vertex Gemini API"}], "external_desc": "Active issue\nLine 2"})
        self.assertEqual(calm_ai.parse_google_incidents(payload, ("gemini", "vertex")), "Active issue")

    def test_hook_malformed_stdin_and_session_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_RUNTIME_DIR=tmp, XDG_STATE_HOME=tmp)
            # Malformed stdin exits 0 with zero stdout.
            bad = subprocess.run(
                [sys.executable, "-I", str(REPO / "calm-ai-hook.py")],
                input="{not json",
                text=True,
                capture_output=True,
                env=env,
            )
            self.assertEqual(bad.returncode, 0)
            self.assertEqual(bad.stdout, "")

            # Claude UserPromptSubmit -> busy session written.
            busy_in = json.dumps({
                "hook_event_name": "UserPromptSubmit",
                "session_id": "s1",
                "cwd": "/home/user/proj-a",
            })
            r1 = subprocess.run(
                [sys.executable, "-I", str(REPO / "calm-ai-hook.py")],
                input=busy_in,
                text=True,
                capture_output=True,
                env=env,
            )
            self.assertEqual(r1.returncode, 0)
            sess_file = Path(tmp) / "calm-ai" / "sessions" / "claude-s1.json"
            self.assertTrue(sess_file.exists())
            self.assertEqual(json.loads(sess_file.read_text())["state"], "busy")

            # agy PreInvocation -> busy session written, answered with empty JSON.
            agy_in = json.dumps({
                "hookEventName": "PreInvocation",
                "conversationId": "c1",
                "workspacePaths": ["/home/user/proj-b"],
            })
            r2 = subprocess.run(
                [sys.executable, "-I", str(REPO / "calm-ai-hook.py")],
                input=agy_in,
                text=True,
                capture_output=True,
                env=env,
            )
            self.assertEqual(r2.returncode, 0)
            agy_file = Path(tmp) / "calm-ai" / "sessions" / "agy-c1.json"
            self.assertEqual(json.loads(agy_file.read_text())["state"], "busy")
            self.assertEqual(json.loads(r2.stdout), {})

            # SessionEnd removes file cleanly.
            end_in = json.dumps({"hook_event_name": "SessionEnd", "session_id": "s1", "cwd": "/home/user/proj-a"})
            subprocess.run(
                [sys.executable, "-I", str(REPO / "calm-ai-hook.py")],
                input=end_in,
                text=True,
                capture_output=True,
                env=env,
            )
            self.assertFalse(sess_file.exists())

    def test_any_running_agy_counts_as_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pid, name in (("10", "bash"), ("11", "agy-helper")):
                (Path(tmp) / pid).mkdir()
                (Path(tmp) / pid / "comm").write_text(name + "\n")
            self.assertFalse(calm_ai.agy_open(Path(tmp)))
            (Path(tmp) / "12").mkdir()
            (Path(tmp) / "12" / "comm").write_text("agy\n")
            self.assertTrue(calm_ai.agy_open(Path(tmp)))

    def test_agy_hooks_are_flat_and_leave_others_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".gemini/config/hooks.json"
            path.parent.mkdir(parents=True)
            guard = {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "guard"}]}]}
            path.write_text(json.dumps({"guard": guard, "calm-ai": {"SessionStart": [{"matcher": "", "hooks": []}]}}))
            home, calm_setup.HOME = calm_setup.HOME, Path(tmp)
            try:
                calm_setup.wire_agy_hooks()
            finally:
                calm_setup.HOME = home
            data = json.loads(path.read_text())
            self.assertEqual(data["guard"], guard)
            self.assertEqual(set(data["calm-ai"]), {"PreInvocation", "Stop"})
            for entries in data["calm-ai"].values():
                self.assertEqual([e["command"] for e in entries], [calm_setup.HOOK_CMD])

    def test_dead_pid_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "sessions"
            sdir.mkdir()
            dead = sdir / "claude-dead.json"
            dead.write_text(json.dumps({
                "tool": "claude",
                "proj": "old",
                "state": "waiting",
                "pid": 99999999,
                "updated_at": 1_766_000_000.0,
            }))
            res = calm_ai.collect_sessions(sdir, 1_766_000_000.0)
            self.assertEqual(res, [])
            self.assertFalse(dead.exists())

    def test_codex_newest_reading_wins(self):
        def line(stamp, used, minutes=300, limit_id="codex"):
            return json.dumps({"timestamp": stamp, "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
                "limit_id": limit_id,
                "primary": {"used_percent": used, "window_minutes": minutes, "resets_at": 1798645549},
                "secondary": None}}})

        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            self.assertEqual(calm_ai.read_codex_limits(logs / "missing"), {})
            (logs / "2026/12").mkdir(parents=True)
            talk = json.dumps({"type": "message", "payload": {"text": 'about "rate_limits"'}})
            (logs / "2026/12/a.jsonl").write_text("\n".join([
                line("2026-12-30T10:00:00Z", 5.0), line("2026-12-30T11:00:00Z", 40.0), talk,
                line("2026-12-30T12:00:00Z", 99.0, limit_id="other"), '{"timestamp": "2026", "rate_limits"']))
            (logs / "2026/12/b.jsonl").write_text(line("2026-12-30T10:30:00Z", 20.0) + "\n")
            got = calm_ai.read_codex_limits(logs)
            self.assertEqual(got["rate_limits"]["five_hour"]["used_percentage"], 40.0)
            now = calm_ai.parse_timestamp("2026-12-30T11:05:00Z")
            p = calm_ai.build_state({}, {}, [], {"codex": True}, now, None, got)["providers"][0]
            self.assertEqual((p["name"], p["rows"][0]["rem"], p["rows"][0]["window"]), ("Codex", 60, "5h"))

            # A long log is read from its end, and a window we don't know is left out.
            (logs / "2026/12/c.jsonl").write_text(
                "x" * calm_ai.CODEX_TAIL_BYTES + "\n" + line("2026-12-30T13:00:00Z", 1.0, 43200) + "\n")
            self.assertEqual(calm_ai.read_codex_limits(logs)["rate_limits"], {})

    def test_openai_status_shows_only_codex(self):
        components = [{"name": "Codex on Web", "status": "major_outage"}, {"name": "CLI", "status": "operational"}]
        self.assertIsNone(calm_ai.parse_openai_status({"components": components}))
        components[1]["status"] = "degraded_performance"
        self.assertEqual(calm_ai.parse_openai_status({"components": components}), "Codex CLI is degraded.")
        incident = {"name": "Slow replies", "status": "investigating", "components": [{"name": "Codex API"}]}
        self.assertEqual(calm_ai.parse_openai_status({"incidents": [incident]}), "Slow replies")

    def test_codex_hook_is_silent_and_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_RUNTIME_DIR=tmp, XDG_STATE_HOME=tmp)
            path = Path(tmp) / "calm-ai/sessions/codex-s1.json"
            for event, state in (("UserPromptSubmit", "busy"), ("PermissionRequest", "waiting"),
                                 ("Interrupt", None), ("UserPromptSubmit", "busy"), ("Stop", None)):
                r = subprocess.run([sys.executable, "-I", str(REPO / "calm-ai-hook.py"), "codex"], text=True,
                                   input=json.dumps({"hook_event_name": event, "session_id": "s1", "cwd": "/a/proj"}),
                                   capture_output=True, env=env)
                self.assertEqual((r.returncode, r.stdout), (0, ""))
                self.assertEqual(json.loads(path.read_text())["state"] if path.exists() else None, state)

    def test_grok_usage(self):
        now = 1_766_000_000.0
        payload = {
            "status": "ok",
            "usedPercent": 0.61,
            "resetsAt": "2027-01-06T14:20:18Z",
        }
        provider = calm_ai.build_grok_provider({"payload": payload, "updated_at": now}, now)
        self.assertEqual(provider["rows"][0]["label"], "Weekly")
        self.assertEqual(provider["rows"][0]["rem"], 99)
        self.assertEqual(len(provider["rows"]), 1)

        low = calm_ai.build_grok_provider(
            {"payload": {"status": "ok", "usedPercent": 90.0, "resetsAt": now + 86400}, "updated_at": now},
            now,
        )
        self.assertEqual(low["rows"][0]["tone"], "strong")
        state = calm_ai.build_state(
            {"grok": {"payload": {"status": "ok", "usedPercent": 90.0, "resetsAt": now + 86400}, "updated_at": now}},
            {},
            [],
            {"claude": False, "agy": False, "codex": False, "grok": True},
            now,
        )
        self.assertEqual(state["bar_state"], "low")

        failed = calm_ai.build_grok_provider(
            {"payload": payload, "updated_at": now, "local_error": "unavailable"},
            now,
        )
        self.assertEqual(failed["meta"], "unavailable")
        self.assertEqual(failed["rows"][0]["rem"], 99)

        self.assertIsNone(provider["outage"])

    def test_codex_setup_keeps_what_is_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".codex").mkdir()
            mine = {"matcher": "x", "hooks": [{"type": "command", "command": "mine"}]}
            (home / ".codex/hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [mine]}}))
            (home / ".codex/config.toml").write_text('# note\n[tui]\nanimations = true\n\n[projects."/a"]\ntrust_level = "trusted"\n')
            for name in ("good", "synced"):
                (home / ".claude/skills" / name).mkdir(parents=True)
                (home / ".claude/skills" / name / "SKILL.md").write_text("x")
            old, codex_setup.HOME = codex_setup.HOME, home
            try:
                codex_setup.main()
                files = [home / ".codex/hooks.json", home / ".codex/config.toml"]
                first = [f.read_text() for f in files]
                codex_setup.main()
                self.assertEqual([f.read_text() for f in files], first)
            finally:
                codex_setup.HOME = old
            hooks = json.loads(first[0])["hooks"]
            self.assertEqual(hooks["PreToolUse"][0], mine)
            self.assertEqual(len(hooks["PreToolUse"]), 3)
            conf = codex_setup.tomllib.loads(first[1])
            self.assertTrue(conf["tui"]["animations"])
            self.assertEqual(conf["project_doc_fallback_filenames"], ["CLAUDE.md"])
            self.assertEqual(conf["projects"], {"/a": {"trust_level": "trusted"}})
            self.assertIn("# note", first[1])
            self.assertEqual([p.name for p in (home / ".agents/skills").iterdir()], ["good"])


if __name__ == "__main__":
    unittest.main()
