from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from builder.mainframe_model import (
    MAINFRAME_MODEL_PREFIX,
    MainframeModelConfig,
    MainframeModelEngine,
    MainframeModelError,
    is_mainframe_model_selection,
    mainframe_model_is_configured,
    mainframe_model_selection,
    selected_mainframe_model_id,
)
from builder.openrouter import RoutedWriterEngine
from builder.writer_engine import GenerationInterrupted


class FakeProcess:
    def __init__(self):
        self.terminated = False
        self.killed = False

    def poll(self):
        return None if not self.terminated and not self.killed else 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class FakeResponse:
    def __init__(self, lines):
        self.lines = list(lines)
        self.closed = False

    def readline(self, _limit=None):
        return self.lines.pop(0) if self.lines else b""

    def close(self):
        self.closed = True


class MainframeSelectionTests(unittest.TestCase):
    def test_selection_round_trip(self):
        selection = mainframe_model_selection("qwen")
        self.assertEqual(selection, MAINFRAME_MODEL_PREFIX + "qwen")
        self.assertTrue(is_mainframe_model_selection(selection))
        self.assertEqual(selected_mainframe_model_id(selection), "qwen")

    def test_invalid_selection_is_rejected(self):
        for model_id in ("", "qwen\nother", "not a model", "../bad"):
            with self.subTest(model_id=model_id):
                with self.assertRaises(ValueError):
                    mainframe_model_selection(model_id)
        with self.assertRaises(ValueError):
            selected_mainframe_model_id("local-model.gguf")


class MainframeConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.key = self.root / "model-tunnel-key"
        self.api_key = self.root / "llm-api-key"
        self.known_hosts = self.root / "known_hosts"
        self.settings = self.root / "mainframe.env"
        for path, value in (
            (self.key, "private-key-fixture"),
            (self.api_key, "model-api-key-fixture"),
            (self.known_hosts, "mini-server ssh-ed25519 AAAAfixture"),
        ):
            path.write_text(value + "\n", encoding="utf-8")
            path.chmod(0o600)
        self.settings.write_text(
            "\n".join([
                "STORYBUILDER_MAINFRAME_SSH_TARGET=tony@mini-server",
                f"STORYBUILDER_MAINFRAME_SSH_KEY_FILE={self.key}",
                f"STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE={self.known_hosts}",
                "STORYBUILDER_MAINFRAME_LOCAL_PORT=18991",
                f"STORYBUILDER_MAINFRAME_API_KEY_FILE={self.api_key}",
                "STORYBUILDER_MAINFRAME_MODEL=qwen",
                "",
            ]),
            encoding="utf-8",
        )
        self.settings.chmod(0o600)

    def tearDown(self):
        self.temp.cleanup()

    def _env(self):
        return patch.dict(os.environ, {
            "STORYBUILDER_MAINFRAME_CONFIG": str(self.settings),
            "STORYBUILDER_MAINFRAME_SSH_TARGET": "",
            "STORYBUILDER_MAINFRAME_SSH_KEY_FILE": "",
            "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE": "",
            "STORYBUILDER_MAINFRAME_LOCAL_PORT": "",
            "STORYBUILDER_MAINFRAME_API_KEY_FILE": "",
            "STORYBUILDER_MAINFRAME_MODEL": "",
        })

    def test_configuration_reads_private_non_executable_key_value_file(self):
        with self._env():
            # Empty environment entries are treated as explicit values, so unset
            # them and rely on the private configuration file.
            for name in (
                "STORYBUILDER_MAINFRAME_SSH_TARGET",
                "STORYBUILDER_MAINFRAME_SSH_KEY_FILE",
                "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
                "STORYBUILDER_MAINFRAME_LOCAL_PORT",
                "STORYBUILDER_MAINFRAME_API_KEY_FILE",
                "STORYBUILDER_MAINFRAME_MODEL",
            ):
                os.environ.pop(name, None)
            config = MainframeModelConfig.load()
        self.assertEqual(config.ssh_target, "tony@mini-server")
        self.assertEqual(config.local_port, 18991)
        self.assertEqual(config.model_id, "qwen")
        self.assertEqual(
            config.base_url, "http://127.0.0.1:18991/v1"
        )

    def test_insecure_settings_file_is_rejected(self):
        self.settings.chmod(0o644)
        with self._env():
            for name in (
                "STORYBUILDER_MAINFRAME_SSH_TARGET",
                "STORYBUILDER_MAINFRAME_SSH_KEY_FILE",
                "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
                "STORYBUILDER_MAINFRAME_LOCAL_PORT",
                "STORYBUILDER_MAINFRAME_API_KEY_FILE",
                "STORYBUILDER_MAINFRAME_MODEL",
            ):
                os.environ.pop(name, None)
            with self.assertRaises(MainframeModelError):
                MainframeModelConfig.load()

    def test_mainframe_option_is_available_only_when_private_files_exist(self):
        with self._env():
            for name in (
                "STORYBUILDER_MAINFRAME_SSH_TARGET",
                "STORYBUILDER_MAINFRAME_SSH_KEY_FILE",
                "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
                "STORYBUILDER_MAINFRAME_LOCAL_PORT",
                "STORYBUILDER_MAINFRAME_API_KEY_FILE",
                "STORYBUILDER_MAINFRAME_MODEL",
            ):
                os.environ.pop(name, None)
            self.assertTrue(mainframe_model_is_configured())
            self.key.chmod(0o644)
            self.assertFalse(mainframe_model_is_configured())


class MainframeTunnelTests(MainframeConfigurationTests):
    def test_tunnel_is_loopback_only_and_forwards_only_qwen_port(self):
        from builder.mainframe_model import MainframeModelEngine

        fake_process = FakeProcess()
        engine = MainframeModelEngine()
        with self._env():
            for name in (
                "STORYBUILDER_MAINFRAME_SSH_TARGET",
                "STORYBUILDER_MAINFRAME_SSH_KEY_FILE",
                "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
                "STORYBUILDER_MAINFRAME_LOCAL_PORT",
                "STORYBUILDER_MAINFRAME_API_KEY_FILE",
                "STORYBUILDER_MAINFRAME_MODEL",
            ):
                os.environ.pop(name, None)
            with patch("builder.mainframe_model.subprocess.Popen", return_value=fake_process) as popen:
                with patch.object(engine, "_models_ready", return_value=True):
                    engine.start("qwen", system_prompt="Writer role")
            command = popen.call_args.args[0]
            self.assertIn("-N", command)
            self.assertIn("-T", command)
            self.assertIn("BatchMode=yes", command)
            self.assertIn("StrictHostKeyChecking=yes", command)
            self.assertIn("ForwardAgent=no", command)
            self.assertIn("ExitOnForwardFailure=yes", command)
            forward = command[command.index("-L") + 1]
            self.assertEqual(
                forward, "127.0.0.1:18991:127.0.0.1:8091"
            )
            self.assertEqual(engine.system_prompt, "Writer role")
            self.assertTrue(engine.child.isalive())
            engine.stop()
        self.assertTrue(fake_process.terminated)

    def test_mainframe_generation_sends_system_prompt_and_streams_only_visible_text(self):
        config = MainframeModelConfig(
            ssh_target="tony@mini-server",
            ssh_key_file=self.key,
            known_hosts_file=self.known_hosts,
            local_port=18991,
            api_key_file=self.api_key,
            model_id="qwen",
            timeout=60,
            max_tokens=321,
        )
        lines = [
            b'data: {"choices":[{"delta":{"content":"A natural "},"finish_reason":null}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{"content":"opening."},"finish_reason":null}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
            b"\n",
            b"data: [DONE]\n",
            b"\n",
        ]
        response = FakeResponse(lines)
        engine = MainframeModelEngine()
        engine.config = config
        engine.model_id = "qwen"
        engine.system_prompt = "Standing Writer prompt"
        engine._api_key = "secret-test-key"
        engine._tunnel_process = FakeProcess()
        chunks = []
        captured = {}

        def open_request(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return response

        engine._open = open_request
        answer = engine.generate("Write this scene.", on_delta=chunks.append)
        self.assertEqual(answer, "A natural opening.")
        self.assertEqual(chunks, ["A natural ", "opening."])
        request = captured["request"]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "http://127.0.0.1:18991/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret-test-key")
        self.assertEqual(payload["messages"][0], {
            "role": "system", "content": "Standing Writer prompt"
        })
        self.assertEqual(payload["messages"][1], {
            "role": "user", "content": "Write this scene."
        })
        self.assertEqual(payload["max_tokens"], 321)
        self.assertTrue(response.closed)

    def test_generation_interruption_is_reported_without_falling_back(self):
        engine = MainframeModelEngine()
        engine.config = MainframeModelConfig(
            ssh_target="tony@mini-server",
            ssh_key_file=self.key,
            known_hosts_file=self.known_hosts,
            local_port=18991,
            api_key_file=self.api_key,
            model_id="qwen",
            timeout=60,
            max_tokens=321,
        )
        engine.model_id = "qwen"
        engine._api_key = "secret-test-key"
        engine._tunnel_process = FakeProcess()
        engine.interrupt_generation()
        with self.assertRaises(GenerationInterrupted):
            engine.generate("Write this scene.")

    def test_routed_writer_selects_mainframe_backend(self):
        class FakeLocal:
            child = None
            def stop(self): self.stopped = True
        class FakeRemote:
            child = None
            def stop(self): self.stopped = True
        class FakeMainframe:
            child = object()
            system_prompt = "Writer prompt"
            model_path = "mainframe:qwen"
            started_at = 1.0
            def start(self, model_id, system_prompt=""):
                self.started = (model_id, system_prompt)
            def stop(self): self.stopped = True
        local, remote, mainframe = FakeLocal(), FakeRemote(), FakeMainframe()
        router = RoutedWriterEngine(local, remote, mainframe)
        router.start("mainframe:qwen", system_prompt="Writer prompt")
        self.assertEqual(router.active_backend, "mainframe")
        self.assertEqual(mainframe.started, ("qwen", "Writer prompt"))
        self.assertEqual(router.system_prompt, "Writer prompt")
        self.assertEqual(router.model_path, "mainframe:qwen")
        self.assertTrue(local.stopped)
        self.assertTrue(remote.stopped)


if __name__ == "__main__":
    unittest.main()
