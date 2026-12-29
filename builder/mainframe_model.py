"""Mainframe Qwen inference over a narrowly scoped OpenSSH local forward.

The model API is never exposed on the LAN. SSH forwards one laptop loopback
port to the mini-server's loopback-only llama.cpp endpoint. Each prompt is
stateless and carries its explicit Writer/Planner system instruction.
"""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from builder.writer_engine import GenerationInterrupted


MAINFRAME_MODEL_PREFIX = "mainframe:"
MAINFRAME_REMOTE_HOST = "127.0.0.1"
MAINFRAME_REMOTE_PORT = 8091
MAINFRAME_HOST_KEY_ALIAS = "mini-server"
MAINFRAME_CONFIG_PATH = Path.home() / ".config" / "storybuilder" / "mainframe.env"
SSH_BINARY = "/usr/bin/ssh"
MAX_KEY_BYTES = 512
MAX_RESPONSE_BYTES = 8_000_000
MAX_EVENT_LINE_BYTES = 1_000_000
DEFAULT_MAX_TOKENS = 4000


class MainframeModelError(RuntimeError):
    """The authenticated mainframe inference connection failed safely."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def mainframe_model_selection(model_id: str = "qwen") -> str:
    value = str(model_id or "").strip()
    if not value or not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", value):
        raise ValueError("Mainframe model ID is invalid.")
    return MAINFRAME_MODEL_PREFIX + value


def is_mainframe_model_selection(value: object) -> bool:
    return isinstance(value, str) and value.startswith(MAINFRAME_MODEL_PREFIX)


def selected_mainframe_model_id(selection: str) -> str:
    if not is_mainframe_model_selection(selection):
        raise ValueError("The selected model is not a Mainframe model.")
    model_id = selection[len(MAINFRAME_MODEL_PREFIX):].strip()
    if not model_id or not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", model_id):
        raise ValueError("Mainframe model ID is invalid.")
    return model_id


def _config_file_values(path: Path) -> dict[str, str]:
    """Read a tiny KEY=value file without executing shell syntax."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    except OSError:
        raise MainframeModelError("Mainframe connection settings are unavailable.") from None

    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_ISLNK(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o077
        or info.st_size > 8_192
    ):
        raise MainframeModelError(
            "Mainframe settings file must be a regular user-owned file with permissions 0600 or stricter."
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise MainframeModelError("Mainframe connection settings could not be read.") from None

    allowed = {
        "STORYBUILDER_MAINFRAME_SSH_TARGET",
        "STORYBUILDER_MAINFRAME_SSH_KEY_FILE",
        "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
        "STORYBUILDER_MAINFRAME_LOCAL_PORT",
        "STORYBUILDER_MAINFRAME_API_KEY_FILE",
        "STORYBUILDER_MAINFRAME_MODEL",
        "STORYBUILDER_MAINFRAME_TIMEOUT",
        "STORYBUILDER_MAINFRAME_MAX_TOKENS",
    }
    values: dict[str, str] = {}
    for line in raw.splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        key, separator, value = item.partition("=")
        if not separator or key not in allowed or key in values:
            raise MainframeModelError("Mainframe settings file contains an unsupported or duplicate setting.")
        value = value.strip()
        if not value or any(char in value for char in "\x00\r\n"):
            raise MainframeModelError("Mainframe settings file contains an invalid value.")
        values[key] = value
    return values


@dataclass(frozen=True)
class MainframeModelConfig:
    ssh_target: str
    ssh_key_file: Path
    known_hosts_file: Path
    local_port: int
    api_key_file: Path
    model_id: str
    timeout: float
    max_tokens: int

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.local_port}/v1"

    @classmethod
    def load(cls) -> "MainframeModelConfig":
        config_path = Path(
            os.environ.get("STORYBUILDER_MAINFRAME_CONFIG", str(MAINFRAME_CONFIG_PATH))
        ).expanduser()
        file_values = _config_file_values(config_path)

        def setting(name: str, default: str = "") -> str:
            return os.environ.get(name, file_values.get(name, default)).strip()

        target = setting("STORYBUILDER_MAINFRAME_SSH_TARGET", "tony@mini-server")
        if not re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+", target):
            raise MainframeModelError("Mainframe SSH target is invalid.")
        key_value = setting("STORYBUILDER_MAINFRAME_SSH_KEY_FILE")
        if not key_value:
            raise MainframeModelError(
                "Mainframe model tunnel is not configured. Set STORYBUILDER_MAINFRAME_SSH_KEY_FILE to the dedicated model-tunnel key."
            )
        key_file = Path(key_value).expanduser()
        known_hosts = Path(
            setting(
                "STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE",
                str(Path.home() / ".ssh" / "known_hosts"),
            )
        ).expanduser()
        api_key_file = Path(
            setting(
                "STORYBUILDER_MAINFRAME_API_KEY_FILE",
                str(Path.home() / ".config" / "evara" / "llm-api-key"),
            )
        ).expanduser()
        model_id = setting("STORYBUILDER_MAINFRAME_MODEL", "qwen")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", model_id):
            raise MainframeModelError("Mainframe model ID is invalid.")
        try:
            local_port = int(setting("STORYBUILDER_MAINFRAME_LOCAL_PORT", "18091"))
            timeout = float(setting("STORYBUILDER_MAINFRAME_TIMEOUT", "600"))
            max_tokens = int(setting("STORYBUILDER_MAINFRAME_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)))
        except ValueError:
            raise MainframeModelError("Mainframe model connection settings contain an invalid number.") from None
        if not 1024 <= local_port <= 65535 or local_port == MAINFRAME_REMOTE_PORT:
            raise MainframeModelError("Mainframe local tunnel port must be between 1024 and 65535 and differ from 8091.")
        if not 10 <= timeout <= 1800:
            raise MainframeModelError("Mainframe model timeout must be between 10 and 1800 seconds.")
        if not 1 <= max_tokens <= 16_384:
            raise MainframeModelError("Mainframe maximum output must be between 1 and 16384 tokens.")
        return cls(
            ssh_target=target,
            ssh_key_file=key_file,
            known_hosts_file=known_hosts,
            local_port=local_port,
            api_key_file=api_key_file,
            model_id=model_id,
            timeout=timeout,
            max_tokens=max_tokens,
        )


def _validate_private_file(path: Path, label: str) -> None:
    try:
        info = path.lstat()
    except OSError:
        raise MainframeModelError(f"{label} file is missing or unavailable.") from None
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_ISLNK(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise MainframeModelError(
            f"{label} file must be regular, owned by this user, and have permissions 0600 or stricter."
        )


def _read_api_key(path: Path) -> str:
    _validate_private_file(path, "Mainframe model API key")
    try:
        info = path.stat()
        if info.st_size < 1 or info.st_size > MAX_KEY_BYTES:
            raise MainframeModelError("Mainframe model API key file has an invalid size.")
        key = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        raise MainframeModelError("Mainframe model API key file could not be read.") from None
    if not key or len(key) > MAX_KEY_BYTES or any(ch.isspace() for ch in key):
        raise MainframeModelError("Mainframe model API key file contains an invalid key.")
    return key


class _TunnelMarker:
    def __init__(self, engine: "MainframeModelEngine"):
        self.engine = engine

    def isalive(self) -> bool:
        process = self.engine._tunnel_process
        return bool(
            self.engine.model_id
            and process is not None
            and process.poll() is None
        )


class MainframeModelEngine:
    """Stateless llama.cpp chat client reached through one SSH local forward."""

    def __init__(self) -> None:
        self.model_id: str | None = None
        self.system_prompt = ""
        self.started_at: float | None = None
        self.prompt_trace = None
        self.config: MainframeModelConfig | None = None
        self._api_key: str | None = None
        self._tunnel_process: subprocess.Popen | None = None
        self._marker = _TunnelMarker(self)
        self._lock = threading.RLock()
        self._interrupt_lock = threading.Lock()
        self._active_response = None
        self._cancel_requested = False
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    @property
    def child(self):
        return self._marker if self.model_id and self._marker.isalive() else None

    @property
    def model_path(self):
        return mainframe_model_selection(self.model_id) if self.model_id else None

    def _trace_record(self, method_name: str, **details):
        trace = self.prompt_trace
        if trace is None:
            return None
        try:
            return getattr(trace, method_name)(**details)
        except Exception:
            return None

    def attach_prompt_trace(self, trace, *, role: str = "scene_writer") -> None:
        with self._lock:
            self.prompt_trace = trace
            if self.model_id is None:
                return
            trace.record_session(
                model_path=mainframe_model_selection(self.model_id),
                runtime_binary="OpenSSH local forward + llama.cpp chat API",
                system_prompt=self.system_prompt,
                context_size=16_384,
                max_tokens=self.config.max_tokens if self.config else DEFAULT_MAX_TOKENS,
                device="Mainframe Qwen over authenticated SSH tunnel",
                runtime_options={
                    "backend": "Mainframe Qwen",
                    "model_id": self.model_id,
                    "transport": "SSH local forward",
                    "local_bind": "127.0.0.1",
                    "remote_model_bind": "127.0.0.1:8091",
                    "streaming": True,
                    "conversation_state": "stateless; each request carries its supplied system and user prompt",
                },
                role=role,
            )

    def detach_prompt_trace(self, trace) -> None:
        with self._lock:
            if self.prompt_trace is trace:
                self.prompt_trace = None

    @staticmethod
    def _port_is_available(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                return False
        return True

    def _ssh_command(self, config: MainframeModelConfig) -> list[str]:
        return [
            SSH_BINARY,
            "-F", "/dev/null",
            "-N",
            "-T",
            "-i", str(config.ssh_key_file),
            "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", f"HostKeyAlias={MAINFRAME_HOST_KEY_ALIAS}",
            "-o", f"UserKnownHostsFile={config.known_hosts_file}",
            "-o", "GlobalKnownHostsFile=/dev/null",
            "-o", "UpdateHostKeys=no",
            "-o", "ClearAllForwardings=yes",
            "-o", "ForwardAgent=no",
            "-o", "RequestTTY=no",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "GatewayPorts=no",
            "-o", "PermitLocalCommand=no",
            "-o", "ConnectTimeout=8",
            "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=2",
            "-o", "LogLevel=ERROR",
            "-L",
            f"127.0.0.1:{config.local_port}:{MAINFRAME_REMOTE_HOST}:{MAINFRAME_REMOTE_PORT}",
            config.ssh_target,
        ]

    def _open(self, request: urllib.request.Request, timeout: float):
        return self._opener.open(request, timeout=timeout)

    def _models_ready(self, config: MainframeModelConfig, api_key: str) -> bool:
        request = urllib.request.Request(
            f"{config.base_url}/models",
            headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
            method="GET",
        )
        with self._open(request, timeout=3.0) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise MainframeModelError("Mainframe model service returned an oversized model list.")
        payload = json.loads(raw.decode("utf-8"))
        models = payload.get("data") if isinstance(payload, dict) else None
        ids = {
            str(item.get("id"))
            for item in models
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        } if isinstance(models, list) else set()
        return config.model_id in ids

    def start(self, model_id: str, system_prompt: str = "") -> None:
        selected = str(model_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", selected):
            raise MainframeModelError("Choose a valid Mainframe model ID.")
        config = MainframeModelConfig.load()
        if selected != config.model_id:
            raise MainframeModelError(
                "The selected Mainframe model does not match the locally configured model ID."
            )
        _validate_private_file(config.ssh_key_file, "Mainframe model SSH private key")
        _validate_private_file(config.api_key_file, "Mainframe model API key")
        if not config.known_hosts_file.is_file() or config.known_hosts_file.is_symlink():
            raise MainframeModelError("SSH known-hosts file is missing or unsafe.")
        known_info = config.known_hosts_file.stat()
        if not stat.S_ISREG(known_info.st_mode) or known_info.st_uid != os.getuid():
            raise MainframeModelError("SSH known-hosts file must be a regular file owned by this user.")
        if not Path(SSH_BINARY).is_file():
            raise MainframeModelError("OpenSSH is not installed at /usr/bin/ssh.")
        api_key = _read_api_key(config.api_key_file)

        # A role change restarts the same model with a different system prompt.
        # Stop only our previous tunnel before checking whether the requested
        # local bind port belongs to an unrelated process.
        self.stop()
        if not self._port_is_available(config.local_port):
            raise MainframeModelError(
                f"Local port {config.local_port} is already in use. StoryBuilder will not attach to an unknown service."
            )
        environment = {
            "HOME": str(Path.home()),
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
        }
        agent_socket = os.environ.get("SSH_AUTH_SOCK")
        if agent_socket:
            environment["SSH_AUTH_SOCK"] = agent_socket
        try:
            self._tunnel_process = subprocess.Popen(
                self._ssh_command(config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                cwd="/",
                env=environment,
                start_new_session=True,
            )
        except OSError:
            self._tunnel_process = None
            raise MainframeModelError("Could not start the mainframe SSH tunnel.") from None

        ready = False
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            process = self._tunnel_process
            if process is None or process.poll() is not None:
                self.stop()
                raise MainframeModelError(
                    "The mainframe SSH tunnel could not be established. Check the dedicated key, host key, and server-side forwarding restriction."
                )
            try:
                if self._models_ready(config, api_key):
                    ready = True
                    break
            except urllib.error.HTTPError as exc:
                status_code = exc.code
                exc.close()
                if status_code in (401, 403):
                    self.stop()
                    raise MainframeModelError(
                        "Mainframe Qwen rejected the API key. Verify the private Evara model key file."
                    ) from None
            except MainframeModelError:
                self.stop()
                raise
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, UnicodeDecodeError, json.JSONDecodeError):
                pass
            time.sleep(0.25)
        if not ready:
            self.stop()
            raise MainframeModelError(
                "The mainframe tunnel started, but Qwen did not become ready on its forwarded endpoint."
            )
        with self._lock:
            self.config = config
            self._api_key = api_key
            self.model_id = selected
            self.system_prompt = str(system_prompt or "")
            self.started_at = time.time()
            with self._interrupt_lock:
                self._cancel_requested = False

    def clear_context(self, timeout: int = 30) -> None:
        del timeout
        if self.model_id is None or not self._marker.isalive():
            raise RuntimeError("Mainframe Qwen is not loaded.")
        # The chat API is stateless. Each turn includes its own complete prompt.

    def interrupt_generation(self) -> bool:
        with self._interrupt_lock:
            self._cancel_requested = True
            response = self._active_response
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        return True

    def stop(self) -> None:
        with self._interrupt_lock:
            self._cancel_requested = True
            response = self._active_response
            self._active_response = None
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        process = self._tunnel_process
        self._tunnel_process = None
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2.0)
            except Exception:
                try:
                    process.kill()
                    process.wait(timeout=2.0)
                except Exception:
                    pass
        with self._lock:
            self.model_id = None
            self.system_prompt = ""
            self.started_at = None
            self.prompt_trace = None
            self.config = None
            self._api_key = None
            with self._interrupt_lock:
                self._cancel_requested = False

    @staticmethod
    def _error_detail(raw: bytes) -> str:
        try:
            value = json.loads(raw[:4096].decode("utf-8", errors="replace"))
        except (TypeError, ValueError):
            return ""
        if isinstance(value, dict):
            error = value.get("error")
            if isinstance(error, dict):
                detail = error.get("message")
            else:
                detail = error
            if isinstance(detail, str):
                return " ".join(detail.split())[:300]
        return ""

    def generate(self, prompt: str, timeout: int | None = None, on_delta=None) -> str:
        with self._lock:
            config = self.config
            model_id = self.model_id
            api_key = self._api_key
            if config is None or not model_id or not api_key or not self._marker.isalive():
                raise RuntimeError("Mainframe Qwen is not loaded. Load the Mainframe model first.")
            with self._interrupt_lock:
                if self._cancel_requested:
                    self._cancel_requested = False
                    raise GenerationInterrupted("Generation stopped by the author.")
            messages = []
            if self.system_prompt.strip():
                messages.append({"role": "system", "content": self.system_prompt})
            messages.append({"role": "user", "content": str(prompt)})
            try:
                max_tokens = config.max_tokens
                temperature = float(os.environ.get("STORYBUILDER_MAINFRAME_TEMPERATURE", "0.8"))
            except ValueError:
                raise MainframeModelError("Mainframe model generation settings are invalid.") from None
            if not 0 <= temperature <= 2:
                raise MainframeModelError("Mainframe temperature must be between 0 and 2.")
            body = {
                "model": model_id,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": False},
                "stream": True,
            }
            request = urllib.request.Request(
                f"{config.base_url}/chat/completions",
                data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                },
                method="POST",
            )
            call_id = self._trace_record(
                "begin_generation", prompt=str(prompt), sent_prompt=str(prompt)
            )
            started = time.monotonic()
            parts: list[str] = []
            metadata: dict[str, Any] = {
                "backend": "Mainframe Qwen",
                "model_id": model_id,
                "stream_chunks": 0,
                "finish_reason": None,
            }
            response = None
            status = "completed"
            error_message = None
            try:
                response = self._open(
                    request,
                    timeout=float(timeout) if timeout is not None else config.timeout,
                )
                with self._interrupt_lock:
                    if self._cancel_requested:
                        response.close()
                        raise GenerationInterrupted("Generation stopped by the author.")
                    self._active_response = response
                total_bytes = 0
                event_data: list[str] = []
                received_done = False

                def process_event(data: str) -> str | None:
                    nonlocal received_done
                    if data.strip() == "[DONE]":
                        received_done = True
                        return None
                    event = json.loads(data)
                    if not isinstance(event, dict):
                        raise MainframeModelError("Mainframe Qwen sent an invalid streaming event.")
                    if "error" in event:
                        raise MainframeModelError("Mainframe Qwen reported a generation error.")
                    choices = event.get("choices") or []
                    if not choices:
                        return None
                    if not isinstance(choices, list) or not isinstance(choices[0], dict):
                        raise MainframeModelError("Mainframe Qwen sent an invalid choice event.")
                    choice = choices[0]
                    if choice.get("finish_reason") is not None:
                        metadata["finish_reason"] = choice.get("finish_reason")
                    delta = choice.get("delta") or {}
                    text = delta.get("content") if isinstance(delta, dict) else None
                    if text is not None and not isinstance(text, str):
                        raise MainframeModelError("Mainframe Qwen sent invalid response text.")
                    return text or None

                while True:
                    with self._interrupt_lock:
                        if self._cancel_requested:
                            raise GenerationInterrupted("Generation stopped by the author.")
                    raw_line = response.readline(MAX_EVENT_LINE_BYTES + 1)
                    if not raw_line:
                        break
                    total_bytes += len(raw_line)
                    if len(raw_line) > MAX_EVENT_LINE_BYTES or total_bytes > MAX_RESPONSE_BYTES:
                        raise MainframeModelError("Mainframe Qwen response exceeded the size limit.")
                    try:
                        line = raw_line.decode("utf-8").rstrip("\r\n")
                    except UnicodeDecodeError:
                        raise MainframeModelError("Mainframe Qwen response contained invalid UTF-8.") from None
                    if not line:
                        if event_data:
                            data = "\n".join(event_data)
                            event_data.clear()
                            try:
                                chunk = process_event(data)
                            except (ValueError, TypeError):
                                raise MainframeModelError("Mainframe Qwen sent invalid streaming data.") from None
                            if chunk:
                                parts.append(chunk)
                                metadata["stream_chunks"] += 1
                                if on_delta is not None:
                                    on_delta(chunk)
                            if received_done:
                                break
                        continue
                    if line.startswith(":"):
                        continue
                    field, separator, value = line.partition(":")
                    if field == "data" and separator:
                        event_data.append(value[1:] if value.startswith(" ") else value)
                if event_data and not received_done:
                    chunk = process_event("\n".join(event_data))
                    if chunk:
                        parts.append(chunk)
                        metadata["stream_chunks"] += 1
                        if on_delta is not None:
                            on_delta(chunk)
                if not received_done and metadata["finish_reason"] is None:
                    raise MainframeModelError("Mainframe Qwen stream ended before reporting completion.")
                if not parts or not "".join(parts).strip():
                    raise MainframeModelError("Mainframe Qwen returned no visible text.")
                answer = "".join(parts).strip()
                return answer
            except GenerationInterrupted:
                status = "interrupted"
                error_message = "Generation stopped by the author."
                raise
            except urllib.error.HTTPError as exc:
                status = "failed"
                error_message = f"Mainframe Qwen returned HTTP {exc.code}."
                exc.close()
                raise MainframeModelError(error_message) from None
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                with self._interrupt_lock:
                    interrupted = self._cancel_requested
                if interrupted:
                    status = "interrupted"
                    error_message = "Generation stopped by the author."
                    raise GenerationInterrupted(error_message) from None
                status = "failed"
                error_message = "Could not reach the mainframe Qwen service."
                raise MainframeModelError(error_message) from None
            except MainframeModelError as exc:
                status = "failed"
                error_message = str(exc)
                raise
            finally:
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
                with self._interrupt_lock:
                    if self._active_response is response:
                        self._active_response = None
                self._trace_record(
                    "finish_generation",
                    call_id=call_id,
                    response="".join(parts),
                    status=status,
                    error=error_message,
                    duration_seconds=time.monotonic() - started,
                    response_metadata=metadata,
                )


def mainframe_model_is_configured() -> bool:
    """Return whether all user-local SSH and API-key prerequisites are present."""
    try:
        config = MainframeModelConfig.load()
        _validate_private_file(config.ssh_key_file, "Mainframe model SSH private key")
        _read_api_key(config.api_key_file)
        info = config.known_hosts_file.lstat()
        return (
            stat.S_ISREG(info.st_mode)
            and not stat.S_ISLNK(info.st_mode)
            and info.st_uid == os.getuid()
        )
    except (OSError, MainframeModelError, ValueError):
        return False
