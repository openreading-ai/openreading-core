"""Run an installed reader without a shell or terminal under one document deadline.

The caller selects documents and supplies the task. Each run starts in a
private working folder containing the staged input and any output schema.
The operator controls the installed reader's tools, permissions, sign-in and
sandbox. Its tools can reach everything that installation permits, including
other files and external services. A private copy protects the original from
ordinary edits. It gives the reader a working directory, without confining it.

The document deadline covers the version probe and the noninteractive read.
A timeout stops the process tree. On failure, OpenReading checks stderr and
recognized error fields for sign-in, permission, usage and model problems.
Agent messages can quote documents, so only error events contribute from stdout.
A failure without a recognized cause becomes `cli_failed`. Error messages omit
the original streams because either can contain credentials or document text.

Environment variables this module reads
--------------------------------------
PATH locates each bundled command. Child programs inherit the operator's exported
environment for native authentication. OpenReading settings and values loaded by
the dotenv reader stay outside that environment.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from time import monotonic
from typing import Any

from openreading.credentials import dotenv_loaded_names
from openreading.types.errors import RetryableError, TerminalError

from .recipes import Recipe


def executable(recipe: Recipe) -> str | None:
    # A relative PATH directory can name a program supplied by a checkout.
    path = os.defpath if "PATH" in dotenv_loaded_names() else os.environ.get("PATH", os.defpath)
    absolute = os.pathsep.join(d for d in path.split(os.pathsep) if os.path.isabs(d))
    binary = shutil.which(recipe.executable, path=absolute)
    if not binary or not os.path.isabs(binary):
        return None
    # Windows can send a batch shim through cmd.exe even with shell=False.
    if Path(binary).suffix.lower() in {".bat", ".cmd"}:
        return None
    return binary


def _check_length(argv: list[str]) -> None:
    if sys.platform == "win32":
        length = len(subprocess.list2cmdline(argv).encode("utf-16-le")) // 2
        too_long = length >= 32767
    else:
        too_long = any(len(os.fsencode(arg)) >= 131072 for arg in argv)
    if too_long:
        raise TerminalError(
            "The CLI arguments exceed the operating system limit.", backend_code="argument_limit"
        )


def _stop_tree(process: subprocess.Popen) -> None:
    with suppress(OSError, subprocess.TimeoutExpired):
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
                check=False,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    if process.poll() is None:
        process.kill()
    process.wait()


def run(
    binary: str, args: list[str], folder: Path, deadline: float, prompt: str = ""
) -> subprocess.CompletedProcess[str]:
    argv = [binary, *args]
    _check_length(argv)
    excluded = dotenv_loaded_names() | {"PWD", "OLDPWD"}
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in excluded and not k.startswith("OPENREADING_")
    }
    env["PWD"] = str(folder)
    try:
        if deadline <= monotonic():
            raise subprocess.TimeoutExpired(argv, 0)
        with subprocess.Popen(
            argv,
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=os.name != "nt",
        ) as process:
            try:
                stdout, stderr = process.communicate(
                    prompt.encode(), timeout=deadline - monotonic()
                )
            except BaseException:
                _stop_tree(process)
                raise
    except subprocess.TimeoutExpired:
        raise RetryableError(
            "The installed reader exceeded the document deadline.", backend_code="timeout"
        ) from None
    except OSError as exc:
        raise TerminalError(
            f"Could not start {Path(binary).name}. Check the installation and executable permissions.",
            backend_code="cli_start_failed",
        ) from exc
    return subprocess.CompletedProcess(
        argv, process.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")
    )


def _failed(detail: str) -> TerminalError:
    # A CLI can echo the document or credential values on either stream.
    message = detail.lower()
    if any(
        token in message
        for token in (
            "401",
            "not logged in",
            "unauthorized",
            "authentication",
            "login required",
            "sign in",
            "invalid api key",
            "token expired",
        )
    ):
        return TerminalError(
            "Sign in again through the configured CLI.", backend_code="auth_rejected"
        )
    if any(token in message for token in ("permission", "approval", "sandbox", "denied")):
        return TerminalError(
            "The CLI could not complete the read with its current sandbox and permissions.",
            backend_code="permission_denied",
        )
    if any(token in message for token in ("rate limit", "usage limit", "429")):
        return TerminalError(
            "The installed reader reached its provider's rate limit.", backend_code="rate_limited"
        )
    if "model" in message:
        return TerminalError(
            "Check the selected model and access through the configured CLI.",
            backend_code="model_error",
        )
    return TerminalError(
        "The installed reader failed. Check its setup and version.", backend_code="cli_failed"
    )


def _codex_error(event: dict) -> str:
    error = event.get("error", event.get("message", ""))
    if isinstance(error, dict):
        return f"{error.get('code', '')} {error.get('message', '')}"
    return str(error)


def _claude_error(event: dict) -> str:
    return f"{event.get('subtype', '')} {event.get('result', '')}"


def _codex_result(stream: str) -> dict[str, Any]:
    answer = ""
    for line in stream.splitlines():
        event = json.loads(line)
        kind = event["type"]
        if kind == "item.completed" and event["item"]["type"] == "agent_message":
            answer = event["item"]["text"]
        elif kind == "turn.failed":
            raise _failed(_codex_error(event))
        elif kind == "turn.completed" and answer:
            return {"answer": answer, "usage": event.get("usage"), "model": event.get("model")}
    raise ValueError("missing terminal event")


def _claude_result(stream: str) -> dict[str, Any]:
    event = json.loads(stream)
    if event.get("is_error"):
        raise _failed(_claude_error(event))
    models = event.get("modelUsage") or {}
    answer = event.get("structured_output")
    if answer is None:
        answer = event.get("result")
    return {
        "answer": answer,
        "usage": event.get("usage"),
        "model": next(iter(models)) if len(models) == 1 else None,
    }


def _answer(recipe: Recipe, completed: subprocess.CompletedProcess[str]) -> dict:
    if completed.returncode:
        # A crash can leave a partial stream containing document text and unrelated metadata.
        details = [completed.stderr]
        if recipe.transport == "codex":
            for line in completed.stdout.splitlines():
                with suppress(ValueError, RecursionError):
                    event = json.loads(line)
                    if isinstance(event, dict) and event.get("type") in ("turn.failed", "error"):
                        details.append(_codex_error(event))
        elif recipe.transport == "claude":
            with suppress(ValueError, RecursionError):
                event = json.loads(completed.stdout)
                if isinstance(event, dict) and event.get("is_error"):
                    details.append(_claude_error(event))
        raise _failed("\n".join(details))
    try:
        if recipe.transport == "codex":
            result = _codex_result(completed.stdout)
        elif recipe.transport == "claude":
            result = _claude_result(completed.stdout)
        else:
            result = {"answer": completed.stdout.strip()}
        if not isinstance(result["answer"], (str, dict)) or result["answer"] == "":
            raise ValueError("missing final answer")
        return result
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise TerminalError(
            "The CLI returned no usable final answer. Check its output format.",
            backend_code="backend_validation",
        ) from None


def read(
    recipe: Recipe,
    folder: Path,
    prompt: str,
    *,
    model: str,
    effort: str | None,
    schema: dict | None,
    deadline: float,
) -> dict[str, Any]:
    binary = executable(recipe)
    if binary is None:
        raise TerminalError(
            f"Install a native {recipe.executable} executable on PATH to use this profile.",
            backend_code="missing_dependency",
        )
    version = None
    if recipe.version_args:
        probe = run(binary, list(recipe.version_args), folder, deadline)
        if probe.returncode or not probe.stdout.strip():
            raise _failed(probe.stderr)
        version = probe.stdout.strip().splitlines()[0]
    args = [token.replace("{model}", model) for token in recipe.args]
    if effort:
        args.extend(token.replace("{effort}", effort) for token in recipe.effort_args)
    if schema and recipe.schema_args:
        encoded = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        if "{schema_file}" in recipe.schema_args:
            (folder / "output-schema.json").write_text(encoded, encoding="utf-8")
        tokens = [
            token.replace("{schema_file}", "output-schema.json").replace("{schema}", encoded)
            for token in recipe.schema_args
        ]
        # The full schema is already in stdin when a native schema argument is too long.
        try:
            _check_length([binary, *args, *tokens])
        except TerminalError:
            pass
        else:
            args.extend(tokens)
    result = _answer(recipe, run(binary, args, folder, deadline, prompt))
    return {**result, "cli_version": version, "requested_model": model}
