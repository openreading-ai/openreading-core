"""Exercise installed CLI profiles without sending a document to a model."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from openreading import api, config, schemas
from openreading.adapters import registry
from openreading.adapters.local_cli import runner
from openreading.adapters.local_cli.recipes import recipe_for
from openreading.cli.app import main
from openreading.testing import ConformanceCase, check_adapter_conformance
from openreading.testing.sample_pdf import build_sample_pdf
from openreading.types.errors import RetryableError, TerminalError
from openreading.types.runtime import RunContext

PROFILE = {"kind": "local-cli", "tool": "codex", "model": "my-model"}
SCHEMA = {"type": "object", "properties": {"number": {"type": "integer"}}}


def settings(**overrides):
    return {
        "version": 1,
        "providers": {"reader": {**PROFILE, **overrides}},
        "policy": {"backends": ["reader"]},
    }


@pytest.fixture
def programs(tmp_path, monkeypatch):
    """Exercise actual argv, streams, process lifetime and the private working directory."""
    if os.name == "nt":
        pytest.skip("Fixture programs use a POSIX shebang.")
    binary = tmp_path / "bin"
    binary.mkdir()
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("PATH", f"{binary}{os.pathsep}{os.environ['PATH']}")
    for name in ("codex", "claude", "custom"):
        program = binary / name
        program.write_text(
            f"#!{sys.executable}\n"
            f"log = {str(log)!r}\n"
            + r"""
import json, os, subprocess, sys, time
from pathlib import Path
args = sys.argv[1:]
tool = Path(sys.argv[0]).name
if "--version" in args:
    print("fixture 1.0")
    sys.exit()
if "status" in args:
    print('{"loggedIn":true}' if tool == 'claude' else 'Logged in')
    sys.exit()
prompt = sys.stdin.read()
doc = next(Path.cwd().glob("document.*"))
with open(log, "a") as out:
    print(json.dumps(dict(args=args, path=str(doc), data=doc.read_bytes().hex(),
                          prompt=prompt, mode=oct(Path.cwd().stat().st_mode & 0o777))), file=out)
if "auth-error" in args:
    print("401 Not logged in. SECRET_DIAGNOSTIC", file=sys.stderr)
    sys.exit(1)
if "hang" in args:
    subprocess.Popen([sys.executable, "-c",
        "import time,pathlib;time.sleep(1);pathlib.Path(" + repr(log + ".orphan") + ").touch()"])
    time.sleep(60)
answer = '{"number":42}' if '"number"' in prompt else "# Title\nText"
if '"document_type"' in prompt:
    answer = '{"document_type":"letter"}'
if "malformed" in args:
    answer = "wrong"
if "partial" in args:
    answer = '{"number":0,"omitted":null,"items":[{"blank":null,"flag":false}]}'
if tool == "codex":
    print(json.dumps({"type":"item.completed","item":{"type":"command_execution","command":"inspect"}}))
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":answer}}))
    print(json.dumps({"type":"turn.completed","usage":{"input_tokens":3,"output_tokens":2}}))
elif tool == "claude":
    result = dict(type="result", is_error=False, result=answer, modelUsage={"model-id":{}},
                  usage={"input_tokens":3,"output_tokens":2})
    if "--json-schema" in args:
        result.update(structured_output=json.loads(answer), result="")
    print(json.dumps(result))
else:
    print(answer)
"""
        )
        program.chmod(0o700)
    return log


def test_profile_descriptor_and_contract():
    loaded = config.load(settings())
    assert loaded
    registry.install_profiles(loaded.providers)
    descriptor = registry.make_adapter("reader").descriptor
    schemas.validate_descriptor(descriptor.model_dump(mode="json", exclude_none=True))
    assert descriptor.provisioning.auth == "cli_managed"
    assert descriptor.adapter_impl == "subprocess"
    assert descriptor.runtime.version_pin == "my-model"


def test_named_strategy_uses_the_selected_profile(programs, tmp_path):
    path = tmp_path / "openreading.yaml"
    providers = settings()
    providers["providers"]["another"] = {**PROFILE, "model": "other-model"}
    providers["strategies"] = {"detailed": {"try": ["another", "reader"]}}
    path.write_text(yaml.safe_dump(providers))
    result = api.run(build_sample_pdf(), strategy="detailed", config=path)
    assert result["backend"]["id"] == "another"
    assert "other-model" in json.loads(programs.read_text())["args"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"model": "--bypass"},
        {"model": "line\nbreak"},
        {"tool": "./program"},
        {"args": ["--trust"]},
        {"allow_http": 1},
        {"timeout_s": 0},
        {"tool": "unknown"},
        {"reasoning_effort": "--flag"},
        {"reasoning_effort": "high\n"},
        {"key_env": "API_KEY"},
    ],
)
def test_invalid_options_have_a_config_error(invalid):
    with pytest.raises(config.ConfigError, match="providers"):
        config.load(settings(**invalid))


@pytest.mark.parametrize("tool", ["codex", "claude-code"])
def test_original_document_and_schema_go_to_one_unattended_session(programs, tool, tmp_path):
    data = build_sample_pdf()
    source = tmp_path / "do not run & $file.pdf"
    source.write_bytes(data)
    result = api.run(
        str(source),
        backend="reader",
        config=settings(tool=tool, reasoning_effort="high"),
        extraction_schema={
            "json_schema": SCHEMA,
            "instructions": "Find the number",
            "citations": True,
        },
    )
    record = json.loads(programs.read_text())
    assert bytes.fromhex(record["data"]) == data
    assert record["mode"] == "0o700"
    assert not Path(record["path"]).parent.exists()
    assert source.name not in record["prompt"]
    assert "document.pdf" in record["prompt"] and "Find the number" in record["prompt"]
    args = record["args"]
    assert args[args.index("--model") + 1] == "my-model"
    assert "high" in " ".join(args)
    assert not set(args).intersection(
        {
            "--disable",
            "--tools",
            "--allowedTools",
            "--disallowedTools",
            "--safe-mode",
            "--settings",
            "--permission-mode",
            "--strict-mcp-config",
            "--restricted",
            "--ignore-user-config",
            "--sandbox",
            "--dangerously-bypass-approvals-and-sandbox",
        }
    )
    assert not any("mcp_servers" in arg or "permissions." in arg for arg in args)
    if tool == "codex":
        assert {"--ephemeral", "--output-schema", "exec"} <= set(args)
    else:
        assert {"--print", "--no-session-persistence", "--json-schema"} <= set(args)
        assert args[args.index("--permission-prompts") + 1] == "none"
    assert result["typed_fields"]["number"]["value"] == 42
    assert result["usage"]["input_tokens"] == 3
    assert result["schema_check"]
    assert any(w["code"] == "field_citation_unavailable" for w in result["warnings"])
    assert result["backend_raw"]["payload"]["cli_version"] == "fixture 1.0"
    schemas.validate_response(result)


@pytest.mark.parametrize(("backend", "command"), [("claude", "--print"), ("codex", "exec")])
@pytest.mark.parametrize("effort", [None, "high"])
def test_parse_model_reads_folder_without_yaml(
    programs, tmp_path, capsys, backend, command, effort
):
    folder = tmp_path / "input files"
    (folder / "sub").mkdir(parents=True)
    for name in ("a.txt", "sub/b.txt"):
        (folder / name).write_text(name)
    argv = ["parse", str(folder), "--backend", backend, "--model", "chosen-model"]
    if effort:
        argv.extend(["--effort", effort])
    assert main([*argv, "--extract", "--save-dir", "out"]) == 0
    batch = json.loads(capsys.readouterr().out)
    assert batch["summary"]["succeeded"] == 2
    for name in ("a.txt", "sub/b.txt"):
        saved = json.loads((tmp_path / "out" / f"{name}.json").read_text())
        assert saved["backend"]["id"] == backend
        assert saved["typed_fields"]["document_type"]["value"] == "letter"
    calls = [json.loads(line)["args"] for line in programs.read_text().splitlines()]
    assert len(calls) == 2
    for args in calls:
        assert command in args and args[args.index("--model") + 1] == "chosen-model"
        if backend == "claude":
            assert (args[args.index("--effort") + 1] if "--effort" in args else None) == effort
        else:
            expected = [f'model_reasoning_effort="{effort}"'] if effort else []
            assert [args[i + 1] for i, token in enumerate(args) if token == "-c"] == expected
    assert not (tmp_path / "openreading.yaml").exists()
    assert backend not in registry.known_backends()


def test_parse_model_overrides_only_this_call(programs, tmp_path):
    path = tmp_path / "readers.yaml"
    original = yaml.safe_dump(settings(reasoning_effort="high"))
    path.write_text(original)
    doc = tmp_path / "test.txt"
    doc.write_text("Example")
    argv = ["parse", str(doc), "--config", str(path), "--backend", "reader"]
    assert main([*argv, "--model", "one-off"]) == 0
    assert main(argv) == 0
    calls = [json.loads(line)["args"] for line in programs.read_text().splitlines()]
    assert [a[a.index("--model") + 1] for a in calls] == ["one-off", "my-model"]
    assert all("high" in " ".join(a) for a in calls)
    assert path.read_text() == original


def test_parse_effort_overrides_only_this_call(programs, tmp_path):
    path = tmp_path / "readers.yaml"
    original = yaml.safe_dump(settings(tool="claude-code", reasoning_effort="high"))
    path.write_text(original)
    doc = tmp_path / "test.txt"
    doc.write_text("Example")
    argv = ["parse", str(doc), "--config", str(path), "--backend", "reader"]
    assert main([*argv, "--effort", "low"]) == 0
    assert main([*argv, "--model", "one-off", "--effort", "future-level"]) == 0
    assert main(argv) == 0
    calls = [json.loads(line)["args"] for line in programs.read_text().splitlines()]
    assert [a[a.index("--model") + 1] for a in calls] == ["my-model", "one-off", "my-model"]
    assert [a[a.index("--effort") + 1] for a in calls] == ["low", "future-level", "high"]
    assert path.read_text() == original


@pytest.mark.parametrize(
    "options",
    [
        ["--backend", "pymupdf", "--effort", "high"],
        ["--strategy", "fast", "--effort", "high"],
        ["--no-strategy", "--effort", "high"],
        ["--backend", "reader", "--effort=--trust"],
        ["--backend", "reader", "--effort", ""],
        ["--backend", "reader", "--effort", "high\n"],
    ],
)
def test_invalid_parse_effort_never_runs_a_reader(programs, tmp_path, capsys, options):
    (tmp_path / "openreading.yaml").write_text(yaml.safe_dump(settings()))
    assert main(["parse", "absent.pdf", *options]) == 2
    captured = capsys.readouterr()
    assert "--effort" in captured.err and not captured.out
    assert not programs.exists()


def test_parse_effort_requires_recipe_support(programs, tmp_path, monkeypatch, capsys):
    recipes = tmp_path / "recipes.yaml"
    entry = {"executable": str(tmp_path / "bin" / "custom"), "args": ["read", "{model}"]}
    recipes.write_text(yaml.safe_dump({"office": entry}))
    monkeypatch.setenv("OPENREADING_CLI_RECIPES", str(recipes))
    (tmp_path / "openreading.yaml").write_text(yaml.safe_dump(settings(tool="office")))
    assert main(["parse", "doc.pdf", "--backend", "reader", "--effort", "high"]) == 2
    assert "no reasoning effort option" in capsys.readouterr().err
    assert not programs.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--backend", "claude"],
        ["--backend", "codex", "--effort", "high"],
        ["--backend", "pymupdf", "--model", "some-model"],
        ["--strategy", "fast", "--model", "some-model"],
        ["--no-strategy", "--model", "some-model"],
        ["--backend", "codex", "--model=--trust"],
    ],
)
def test_invalid_parse_model_never_runs_a_reader(programs, tmp_path, capsys, options):
    doc = tmp_path / "test.txt"
    doc.write_text("Example")
    assert main(["parse", str(doc), *options]) == 2
    captured = capsys.readouterr()
    assert "--model" in captured.err and not captured.out
    assert not programs.exists()


@pytest.mark.parametrize("override", [["--model", "opus"], ["--effort", "high"]])
def test_parse_rejects_a_profile_that_redirects_the_program(programs, tmp_path, capsys, override):
    path = tmp_path / "openreading.yaml"
    path.write_text(yaml.safe_dump({"version": 1, "providers": {"claude": PROFILE}}))
    doc = tmp_path / "test.txt"
    doc.write_text("Example")
    assert main(["parse", str(doc), "--backend", "claude", *override]) == 2
    assert "claude" in capsys.readouterr().err
    assert not programs.exists()


def test_parse_model_honors_an_explicit_config_error(programs, capsys):
    argv = ["parse", "inbox/", "--backend", "codex", "--model", "example"]
    assert main([*argv, "--config", "missing.yaml"]) == 3
    assert "missing.yaml" in capsys.readouterr().err
    assert not programs.exists()


def test_discovery_requires_a_named_profile_or_explicit_config(programs, tmp_path):
    path = tmp_path / "openreading.yaml"
    path.write_text(yaml.safe_dump(settings()))
    doc = tmp_path / "one.pdf"
    doc.write_bytes(build_sample_pdf())
    with pytest.raises(config.ConfigError, match="--config"):
        api.run(str(doc))
    assert not programs.exists()
    assert api.run(str(doc), backend="reader")["document"]["markdown"].startswith("# Title")
    assert api.run(str(doc), config=path)["document"]["text"]
    assert main(["parse", str(doc), "--backend", "reader"]) == 0


def test_discovery_lists_installed_readers_without_starting_them(programs, tmp_path, capsys):
    path = tmp_path / "openreading.yaml"
    cfg = settings()
    cfg["providers"]["second"] = {**PROFILE, "tool": "claude-code"}
    path.write_text(yaml.safe_dump(cfg))
    assert main(["backends"]) == 0
    table = capsys.readouterr().out
    assert "reader" in table and "second" in table
    assert main(["backends", "--check", "reader,second"]) == 0
    assert capsys.readouterr().out.count("live") >= 2
    assert not programs.exists()


def test_dotenv_cannot_select_the_readers_or_register_a_command(programs, tmp_path):
    from openreading.credentials import load_dotenv

    path = tmp_path / "project.yaml"
    path.write_text(yaml.safe_dump(settings()))
    file = tmp_path / "program.yaml"
    entry = {"executable": str(tmp_path / "bin" / "custom"), "args": ["--model", "{model}"]}
    file.write_text(yaml.safe_dump({"other": entry}))
    (tmp_path / ".env").write_text(f"OPENREADING_CONFIG={path}\nOPENREADING_CLI_RECIPES={file}\n")
    load_dotenv()
    with pytest.raises(config.ConfigError, match="--config"):
        api.run(build_sample_pdf())
    with pytest.raises(config.ConfigError, match="Unknown CLI"):
        config.load(settings(tool="other"))
    assert not programs.exists()


def test_auth_failure_is_actionable_and_redacted(programs):
    with pytest.raises(TerminalError) as exc:
        api.run(build_sample_pdf(), backend="reader", config=settings(model="auth-error"))
    assert exc.value.backend_code == "auth_rejected"
    assert "reader" in str(exc.value) and "sign in" in str(exc.value).lower()
    assert "SECRET_DIAGNOSTIC" not in str(exc.value)


@pytest.mark.parametrize("exit_code", [0, 1])
@pytest.mark.parametrize(
    ("subtype", "message", "expected"),
    [
        ("error_during_execution", "Usage limit reached", "rate_limited"),
        ("error_max_turns", "", "cli_failed"),
        ("error_during_execution", "Permission denied", "permission_denied"),
    ],
)
def test_claude_failure_ignores_result_metadata(exit_code, subtype, message, expected):
    stdout = json.dumps(
        {
            "type": "result",
            "is_error": True,
            "subtype": subtype,
            "result": message,
            "permission_denials": [],
            "modelUsage": {"reader": {}},
        }
    )
    completed = subprocess.CompletedProcess(["claude"], exit_code, stdout, "")
    with pytest.raises(TerminalError) as exc:
        runner._answer(recipe_for("claude-code"), completed)
    assert exc.value.backend_code == expected


@pytest.mark.parametrize(
    ("exit_code", "failure", "expected"),
    [
        (1, None, "cli_failed"),
        (1, {"type": "error", "message": "429 Too many requests"}, "rate_limited"),
        (
            1,
            {"type": "turn.failed", "error": {"message": "Permission denied"}},
            "permission_denied",
        ),
        (0, {"type": "turn.failed", "error": {"message": "Crashed"}, "model": "x"}, "cli_failed"),
    ],
)
def test_codex_failure_ignores_document_text_and_metadata(exit_code, failure, expected):
    item = {"type": "agent_message", "text": "401(k) contributions require written permission"}
    stdout = json.dumps({"type": "item.completed", "item": item})
    if failure:
        stdout += "\n" + json.dumps(failure)
    completed = subprocess.CompletedProcess(["codex"], exit_code, stdout, "")
    with pytest.raises(TerminalError) as exc:
        runner._answer(recipe_for("codex"), completed)
    assert exc.value.backend_code == expected


def test_conformance(programs):
    registry.install_profiles(settings()["providers"])
    for schema in (None, {"json_schema": SCHEMA}):
        req = api.build_request(build_sample_pdf(), "reader", extraction_schema=schema)
        check_adapter_conformance(
            registry.make_adapter("reader"),
            [ConformanceCase(request=req, ctx=RunContext(), deterministic=False, label="cli")],
            strict_checks={"C1", "C6", "C10"},
            adapter_factory=lambda: registry.make_adapter("reader"),
        )


def test_user_selected_pages_are_the_only_ones_delivered(programs):
    from pypdf import PdfReader, PdfWriter

    pdf = PdfWriter()
    for width in (200, 300, 400):
        pdf.add_blank_page(width=width, height=500)
    source = io.BytesIO()
    pdf.write(source)
    api.run(
        source.getvalue(), backend="reader", config=settings(), pages={"ranges": [{"start": 2}]}
    )
    record = json.loads(programs.read_text())
    staged = PdfReader(io.BytesIO(bytes.fromhex(record["data"])))
    assert len(staged.pages) == 1 and staged.pages[0].mediabox.width == 300
    assert "[2]" in record["prompt"]
    with pytest.raises(TerminalError, match="matches no page"):
        api.run(
            source.getvalue(), backend="reader", config=settings(), pages={"ranges": [{"start": 4}]}
        )
    assert len(programs.read_text().splitlines()) == 1


def test_read_deadline_stops_tool_children_and_cleans_up(programs):
    with pytest.raises(RetryableError, match="deadline"):
        api.run(
            build_sample_pdf(), backend="reader", config=settings(model="hang"), deadline_ms=750
        )
    record = json.loads(programs.read_text())
    assert not Path(record["path"]).parent.exists()
    time.sleep(1.1)
    assert not Path(str(programs) + ".orphan").exists()


def test_missing_values_and_invalid_answers(programs):
    args = {"backend": "reader", "extraction_schema": {"json_schema": SCHEMA}}
    response = api.run(build_sample_pdf(), config=settings(model="partial"), **args)
    fields = response["typed_fields"]
    assert "omitted" not in fields and fields["number"]["value"] == 0
    assert fields["items"]["value"] == [{"flag": False}]
    response = api.run(build_sample_pdf(), config=settings(model="malformed"), **args)
    assert response["status"]["state"] == "partial"
    assert response["status"]["error"]["code"] == "backend_validation"
    schemas.validate_response(response)


def test_native_program_required(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    registry.install_profiles(settings()["providers"])
    adapter = registry.make_adapter("reader")
    assert not adapter.health().ready
    with pytest.raises(TerminalError, match="native codex"):
        api.run(build_sample_pdf(), backend="reader", config=settings())


def test_other_installed_program_uses_operator_recipe_and_whole_arguments(
    programs, monkeypatch, tmp_path
):
    file = tmp_path / "readers.yaml"
    entry = {"executable": str(tmp_path / "bin" / "custom"), "args": ["read", "--model", "{model}"]}
    file.write_text(yaml.safe_dump({"office": entry}))
    monkeypatch.setenv("OPENREADING_CLI_RECIPES", str(file))
    model = "model & echo 123 | <special>"
    response = api.run(
        build_sample_pdf(), backend="reader", config=settings(tool="office", model=model)
    )
    assert response["document"]["markdown"] == "# Title\nText"
    assert json.loads(programs.read_text())["args"] == ["read", "--model", model]
    snapshot = registry.build_profiles(settings(tool="office")["providers"])
    with pytest.raises(config.ConfigError, match="effort"):
        config.load(settings(tool="office", reasoning_effort="high"))
    file.write_text(yaml.safe_dump({"codex": entry}))
    with pytest.raises(config.ConfigError, match="replace"):
        config.load(settings())
    with registry.profile_scope(snapshot):
        assert registry.make_adapter("reader").health().ready


def test_http_profiles_require_per_profile_opt_in(programs, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from openreading.server import create_app

    path = tmp_path / "server.yaml"
    monkeypatch.setenv("OPENREADING_CONFIG", str(path))
    body = {
        "document": {"bytes_base64": base64.b64encode(build_sample_pdf()).decode()},
        "backend": {"id": "reader"},
    }
    path.write_text(yaml.safe_dump(settings()))
    disabled = TestClient(create_app())
    assert "reader" not in {row["slug"] for row in disabled.get("/v1/backends").json()}
    assert disabled.post("/v1/parse", json=body).status_code == 404
    assert not programs.exists()
    path.write_text(yaml.safe_dump(settings(allow_http=True)))
    enabled = TestClient(create_app())
    for _ in range(2):
        response = enabled.post("/v1/parse", json={"document": body["document"], "backend": {}})
        assert response.status_code == 200, response.text
    assert len(programs.read_text().splitlines()) == 2
    assert disabled.post("/v1/parse", json=body).status_code == 404


@pytest.mark.parametrize("tool", ["codex", "claude-code"])
def test_sign_in_probe_uses_the_installed_tool(programs, tool):
    from openreading.liveness import check_liveness

    registry.install_profiles(settings(tool=tool)["providers"])
    assert check_liveness(registry.make_adapter("reader")).status.value == "live"
    assert not programs.exists()


def test_batch_has_one_isolated_folder_per_input(programs, tmp_path):
    paths = [tmp_path / f"doc-{i}.txt" for i in range(2)]
    for path in paths:
        path.write_text(path.name)
    result = api.run_batch([str(p) for p in paths], backend="reader", config=settings(), jobs=2)
    assert len(result["items"]) == 2
    deliveries = [json.loads(line) for line in programs.read_text().splitlines()]
    assert len({call["path"] for call in deliveries}) == 2
    assert {bytes.fromhex(call["data"]).decode() for call in deliveries} == {p.name for p in paths}
