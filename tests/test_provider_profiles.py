"""Provider profiles: the `providers:` block of `openreading.yaml`, on every surface that reads it.

The grammar is proved twice, once as file text against the schema and once as a mapping built in
Python against `openreading.config.validate_providers` (law PF2), because the two paths share no
code. The rest proves that a profile is an ordinary backend id once installed: the CLI accepts
it, the router falls back past it, the server lists it, and a request still cannot point it at
another host. HTTP is respx throughout, so no socket opens.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import textwrap

import httpx
import pytest
import respx

from openreading import api, config
from openreading.adapters import registry
from openreading.adapters.registry import (
    BUILTIN_ADAPTERS,
    build_registry,
    install_profiles,
    installed_profiles,
    known_backends,
    make_adapter,
)
from openreading.cli.app import main
from openreading.testing.sample_pdf import build_sample_pdf
from openreading.types.errors import TerminalError
from openreading.types.request import OpenReadingRequest

pytest.importorskip("pymupdf", reason="pymupdf (rasterizer) not installed")

BASE = "https://llm.example.test/v1"
CHAT = f"{BASE}/chat/completions"
PROFILE = {
    "kind": "openai-compatible",
    "base_url": BASE,
    "model": "vision-1",
    "key_env": "EXAMPLE_LLM_API_KEY",
}
YAML = textwrap.dedent(
    f"""\
    version: 1
    providers:
      example-llm:
        kind: openai-compatible
        base_url: {BASE}
        model: vision-1
        key_env: EXAMPLE_LLM_API_KEY
      local-llm:
        kind: openai-compatible
        base_url: http://localhost:11434/v1
        model: llava
    """
)


def _reply(content: str) -> dict:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def _allow_origin(monkeypatch) -> None:
    """A remote profile reads its key from the environment only once the operator lists its
    origin (`openreading.credentials`, the provider key binding)."""
    monkeypatch.setenv("OPENREADING_PROVIDER_ORIGINS", "https://llm.example.test")


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "doc.pdf"
    p.write_bytes(build_sample_pdf())
    return str(p)


@pytest.fixture
def yaml_file(tmp_path):
    """An openreading.yaml in the working directory, which the autouse fixture made tmp_path."""

    def write(text: str = YAML):
        (tmp_path / "openreading.yaml").write_text(text)
        return tmp_path / "openreading.yaml"

    return write


# --- grammar: accepted ------------------------------------------------------------------------


def test_a_file_with_profiles_loads_and_exposes_the_block(yaml_file):
    loaded = config.load(str(yaml_file()))
    assert loaded is not None
    assert set(loaded.providers) == {"example-llm", "local-llm"}
    assert "key_env" not in loaded.providers["local-llm"]


@pytest.mark.parametrize("extract", [False, True])
@respx.mock
def test_profile_selects_reasoning_effort_per_call(pdf, yaml_file, extract):
    path = yaml_file(YAML + "    reasoning_effort: none\n")
    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_reply('{"name":"Orion"}' if extract else "Orion"))
    )
    api.run(
        pdf,
        backend="local-llm",
        config=str(path),
        extraction_schema={"instructions": "Read the name"} if extract else None,
    )
    assert json.loads(route.calls.last.request.content)["reasoning_effort"] == "none"
    api.run(pdf, backend="local-llm", config=str(yaml_file()))
    assert "reasoning_effort" not in json.loads(route.calls.last.request.content)


@pytest.mark.parametrize(
    "settings", [{"reasoning_effort": "low"}, {"pdf_orientation": "auto"}, {"pdf_dpi": 250}]
)
def test_registry_fingerprint_distinguishes_read_settings(settings):
    from openreading.ledger.header import registry_fingerprint

    install_profiles({"example-llm": PROFILE})
    previous = registry_fingerprint()
    install_profiles({"example-llm": {**PROFILE, **settings}})
    assert registry_fingerprint() != previous


@respx.mock
def test_custom_pdf_dpi_reaches_renderer_and_raw_result(pdf, yaml_file):
    import pymupdf

    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_reply("Orion"))
    )
    path = yaml_file(YAML + "    pdf_dpi: 200\n")
    result = api.run(
        pdf, backend="local-llm", config=str(path), pages={"ranges": [{"start": 1, "end": 1}]}
    )
    parts = json.loads(route.calls.last.request.content)["messages"][0]["content"]
    url = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
    sent = pymupdf.Pixmap(base64.b64decode(url.split(",")[1]))
    with pymupdf.open(pdf) as doc:
        expected = doc[0].get_pixmap(dpi=200)
    assert (sent.width, sent.height) == (expected.width, expected.height)
    assert result["backend_raw"]["payload"]["pdf_render"][0]["dpi"] == 200


@pytest.mark.parametrize("extract", [True, False])
@respx.mock
def test_auto_orients_wire_image_and_keeps_source_coordinates(monkeypatch, yaml_file, extract):
    import pymupdf

    from openreading.adapters import _page_orientation as detector

    with pymupdf.open() as doc:
        doc.new_page()
        page = doc.new_page(width=220, height=160)
        page.insert_text((30, 40), "Item: Orion")
        page.set_rotation(90)
        box = page.search_for("Item: Orion")[0] * page.rotation_matrix
        original = page.rect
        expected = page.get_pixmap(matrix=pymupdf.Matrix(2, 2).prerotate(90))
        pdf_bytes = doc.tobytes()

    def detect(page, *, deadline):
        assert page.number == 1 and page.rotation == 90
        return detector.PageOrientation(90, "rotated", "ocr_agreement")

    monkeypatch.setattr(detector, "detect_pdf_orientation", detect)
    path = yaml_file(YAML + "    pdf_dpi: 144\n    pdf_orientation: auto\n")
    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_reply('{"item":"Orion"}' if extract else "Orion"))
    )
    result = api.run(
        pdf_bytes,
        mime_type="application/pdf",
        backend="local-llm",
        config=str(path),
        pages={"ranges": [{"start": 2, "end": 2}]},
        extraction_schema={
            "citations": True,
            "json_schema": {"properties": {"item": {"type": "string"}}},
        }
        if extract
        else None,
    )
    messages = json.loads(route.calls.last.request.content)["messages"]
    url = next(p["image_url"]["url"] for p in messages[0]["content"] if p["type"] == "image_url")
    sent = pymupdf.Pixmap(base64.b64decode(url.split(",")[1]))
    assert (sent.width, sent.height, sent.samples) == (
        expected.width,
        expected.height,
        expected.samples,
    )
    assert result["backend_raw"]["payload"]["pdf_render"] == [
        {
            "page": 2,
            "dpi": 144,
            "clockwise": 90,
            "orientation": "rotated",
            "reason": "ocr_agreement",
        }
    ]
    if extract:
        citation = result["typed_fields"]["item"]["citations"][0]
        assert citation["page"] == citation["bbox"]["page"] == 2
        assert [citation["bbox"][k] for k in ("x", "y", "w", "h")] == pytest.approx(
            [
                box.x0 / original.width,
                box.y0 / original.height,
                box.width / original.width,
                box.height / original.height,
            ]
        )
    else:
        assert result["document"]["pages"][0]["page_number"] == 2


@pytest.mark.parametrize(
    "status,reason,ocr",
    [
        ("abstained", "test_reason", "auto"),
        ("unavailable", "test_reason", "auto"),
        ("unavailable", "ocr_disabled", "off"),
    ],
)
@respx.mock
def test_uncertain_orientation_keeps_pixels_and_warns(
    monkeypatch, pdf, yaml_file, status, reason, ocr
):
    from openreading.adapters import _page_orientation as detector

    respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_reply("Orion"))
    )

    def detect(*args, **kwargs):
        assert ocr != "off", "request disabled OCR but started a local probe"
        return detector.PageOrientation(0, status, reason)

    monkeypatch.setattr(detector, "detect_pdf_orientation", detect)

    def parse():
        result = api.run(
            pdf,
            backend="local-llm",
            pages={"ranges": [{"start": 1, "end": 1}]},
            features={"ocr": ocr},
        )
        parts = json.loads(respx.calls.last.request.content)["messages"][0]["content"]
        return result, next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")

    yaml_file()
    original, pixels = parse()
    assert "pdf_render" not in original["backend_raw"]["payload"]
    yaml_file(YAML + "    pdf_orientation: auto\n")
    oriented, auto_pixels = parse()
    assert auto_pixels == pixels
    assert oriented["backend_raw"]["payload"]["pdf_render"][0]["reason"] == reason
    assert any(
        w["code"] == "page_orientation_unconfirmed" and "page 1" in w["message"]
        for w in oriented["warnings"]
    )


@pytest.mark.parametrize(
    "setting,value",
    [("pdf_dpi", True), ("pdf_dpi", 601), ("pdf_dpi", 0), ("pdf_orientation", "clockwise")],
)
def test_invalid_pdf_render_settings(pdf, yaml_file, setting, value):
    import yaml

    provider = {"local-example": {**PROFILE, setting: value}}
    with pytest.raises(config.ConfigError, match=setting):
        config.validate_providers(provider)
    with pytest.raises(config.ConfigError, match=setting):
        config.load(str(yaml_file(yaml.safe_dump({"version": 1, "providers": provider}))))


@pytest.mark.parametrize("effort", ["", "made-up", None, 3, {}])
def test_invalid_reasoning_effort_is_rejected_in_file_and_mapping(yaml_file, effort):
    import yaml

    provider = {"local-example": {**PROFILE, "reasoning_effort": effort}}
    with pytest.raises(config.ConfigError, match="reasoning_effort"):
        config.validate_providers(provider)
    with pytest.raises(config.ConfigError, match="reasoning_effort"):
        config.load(str(yaml_file(yaml.safe_dump({"version": 1, "providers": provider}))))


def test_a_file_without_profiles_has_an_empty_block(yaml_file):
    loaded = config.load(str(yaml_file("version: 1\n")))
    assert loaded is not None and loaded.providers == {}


# --- grammar: refused, file text and Python mapping alike -------------------------------------

_BAD_PROFILES = [
    pytest.param({**PROFILE, "api_key": "sk-1"}, "api_key", id="unknown-key"),
    pytest.param({k: v for k, v in PROFILE.items() if k != "model"}, "model", id="no-model"),
    pytest.param({k: v for k, v in PROFILE.items() if k != "base_url"}, "base_url", id="no-url"),
    pytest.param({**PROFILE, "kind": "anthropic"}, "kind", id="wrong-kind"),
    pytest.param({**PROFILE, "base_url": "ftp://llm.example.test"}, "base_url", id="ftp"),
    pytest.param({**PROFILE, "base_url": "https://"}, "base_url", id="no-host"),
    # urlsplit lowercases the scheme, so only the schema's lowercase pattern catches this one.
    pytest.param({**PROFILE, "base_url": "HTTPS://llm.example.test/v1"}, "base_url", id="upper"),
    # Python's `$` also matches before a final newline, so the whole string must be the URL.
    pytest.param({**PROFILE, "base_url": "https://llm.example.test/v1\n"}, "base_url", id="nl"),
    pytest.param({**PROFILE, "model": ""}, "model", id="empty-model"),
    pytest.param({**PROFILE, "key_env": "sk-live-abc123"}, "key_env", id="key-value"),
    pytest.param({**PROFILE, "key_env": "openrouter_key"}, "key_env", id="lowercase-var"),
    pytest.param({**PROFILE, "key_env": "OPENROUTER_API_KEY\n"}, "key_env", id="var-nl"),
]


@pytest.mark.parametrize(("profile", "where"), _BAD_PROFILES)
def test_a_bad_profile_is_refused_from_a_file(yaml_file, profile, where):
    import yaml

    path = yaml_file(yaml.safe_dump({"version": 1, "providers": {"example-llm": profile}}))
    with pytest.raises(config.ConfigError) as ei:
        config.load(str(path))
    assert "providers" in str(ei.value)


@pytest.mark.parametrize(("profile", "where"), _BAD_PROFILES)
def test_a_bad_profile_is_refused_from_python(profile, where):
    with pytest.raises(config.ConfigError) as ei:
        config.validate_providers({"example-llm": profile})
    assert "providers/example-llm" in str(ei.value)
    assert where in str(ei.value)


@pytest.mark.parametrize(
    ("profile", "fragment"),
    [
        ({**PROFILE, "key_env": "OPENREADING_LEDGER"}, "OPENREADING_"),
        ({**PROFILE, "base_url": "https://user:sk-1@llm.example.test/v1"}, "user or password"),
        ({**PROFILE, "base_url": "https://llm.example.test:port/v1"}, "base_url"),
        ({**PROFILE, "base_url": 7}, "base_url"),
        ({**PROFILE, "key_env": 7}, "key_env"),
        ("not a mapping", "mapping"),
    ],
)
def test_checks_the_schema_cannot_express(profile, fragment):
    """These pass or bypass the schema, so `validate_providers` is the only thing refusing them."""
    with pytest.raises(config.ConfigError) as ei:
        config.load({"version": 1, "providers": {"example-llm": profile}})
    assert fragment in str(ei.value)


@pytest.mark.parametrize("name", ["OpenRouter", "strategy:cheap", "has space", 7])
def test_a_profile_name_must_be_a_backend_slug(name):
    with pytest.raises(config.ConfigError):
        config.validate_providers({name: PROFILE})


def test_the_block_itself_must_be_a_mapping():
    with pytest.raises(config.ConfigError):
        config.validate_providers(["example-llm"])
    assert config.validate_providers(None) == {}


# --- the shadow rule --------------------------------------------------------------------------


def test_a_profile_that_shadows_a_built_in_is_a_config_error(yaml_file):
    shadow = YAML.replace("example-llm:", "pymupdf:")
    with pytest.raises(config.ConfigError) as ei:
        config.load(str(yaml_file(shadow)))
    assert "'pymupdf' is a built-in backend id" in str(ei.value)
    with pytest.raises(config.ConfigError):
        config.load({"version": 1, "providers": {"pymupdf": PROFILE}})
    with pytest.raises(config.ConfigError):
        install_profiles({"pymupdf": PROFILE})
    assert make_adapter("pymupdf").descriptor.type.value == "oss_library"


def test_a_shadowing_file_exits_3_on_the_cli(yaml_file, pdf, capsys):
    yaml_file(YAML.replace("example-llm:", "tesseract:"))
    assert main(["parse", pdf, "--backend", "pymupdf"]) == 3
    assert "built-in backend id" in capsys.readouterr().err
    assert main(["route", pdf]) == 3


# --- the registry -----------------------------------------------------------------------------


def test_installed_profiles_join_every_catalog_read():
    assert known_backends().keys() == BUILTIN_ADAPTERS.keys()  # law P5: nothing installed
    install_profiles({"example-llm": PROFILE})
    assert list(known_backends())[-1] == "example-llm"
    assert make_adapter("example-llm").descriptor.id == "example-llm"
    assert build_registry().get("example-llm") is not None
    assert installed_profiles()["example-llm"].key_env == "EXAMPLE_LLM_API_KEY"
    install_profiles(None)
    with pytest.raises(KeyError):
        make_adapter("example-llm")


def test_a_bad_install_keeps_the_previous_set():
    install_profiles({"example-llm": PROFILE})
    with pytest.raises(config.ConfigError):
        install_profiles({"other": {**PROFILE, "kind": "nope"}})
    assert set(installed_profiles()) == {"example-llm"}


def test_profiles_move_the_ledger_registry_fingerprint():
    from openreading.ledger.header import registry_fingerprint

    before = registry_fingerprint()
    install_profiles({"example-llm": PROFILE})
    assert registry_fingerprint() != before


@pytest.mark.parametrize(
    "replacement", ["http://localhost:11435/v1", "http://localhost:11434/other"]
)
@respx.mock
def test_resume_refuses_a_changed_profile_endpoint(
    replacement, yaml_file, pdf, tmp_path, monkeypatch
):
    from openreading.ledger.header import HeaderMismatch

    monkeypatch.setenv("OPENREADING_LEDGER", str(tmp_path / "ledger"))
    source = YAML + "strategies:\n  read-one:\n    steps:\n      - backend: local-llm\n"
    monkeypatch.setenv("OPENREADING_CONFIG", str(yaml_file(source)))
    armed = []

    def stop(run_id):
        armed.append(run_id)
        raise InterruptedError("stopped before submission")

    with pytest.raises(InterruptedError):
        api.run(pdf, strategy="read-one", on_run_armed=stop)
    header = (tmp_path / "ledger" / f"{armed[0]}.header.json").read_text()
    assert "http://localhost:11434" not in header
    yaml_file(source.replace("http://localhost:11434/v1", replacement))
    with pytest.raises(HeaderMismatch) as mismatch:
        api.resume_run(armed[0])
    assert "config_hash" in {field[0] for field in mismatch.value.fields}
    assert not respx.calls


def test_loading_a_file_with_profiles_never_imports_the_strategy_engine(yaml_file):
    """Law P6 with a `providers:` block present, in a fresh process."""
    path = yaml_file()
    script = textwrap.dedent(
        f"""
        import sys
        from openreading import config
        loaded = config.load({str(path)!r})
        assert loaded.providers
        leaked = [m for m in sys.modules if m.startswith("openreading.strategies")]
        assert not leaked, leaked
        print("OK")
        """
    )
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert out.returncode == 0 and "OK" in out.stdout, out.stderr


# --- surfaces ---------------------------------------------------------------------------------


@respx.mock
def test_cli_parse_accepts_a_profile_id(yaml_file, pdf, capsys, monkeypatch):
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-cli")
    _allow_origin(monkeypatch)
    yaml_file()
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply("# Hello")))
    assert main(["parse", pdf, "--backend", "example-llm"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["backend"]["id"] == "example-llm"
    assert out["document"]["markdown"].startswith("# Hello")


def test_cli_profile_is_unknown_without_the_file(pdf):
    with pytest.raises(SystemExit):
        main(["parse", pdf, "--backend", "example-llm"])


def test_cli_explicit_config_flag_installs_its_profiles(tmp_path, pdf, capsys):
    other = tmp_path / "elsewhere.yaml"
    other.write_text(YAML)
    assert main(["route", pdf, "--config", str(other)]) in (0, 4)
    assert "example-llm" in installed_profiles()
    installed = dict(installed_profiles())
    assert main(["route", pdf, f"--config={other}"]) in (0, 4)
    assert installed_profiles() == installed


def test_cli_backends_lists_profiles_with_their_key_var(yaml_file, capsys):
    yaml_file()
    assert main(["backends"]) == 0
    rows = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()[1:]}
    assert "EXAMPLE_LLM_API_KEY" in rows["example-llm"]
    assert rows["example-llm"].split()[2] == "no"
    assert rows["local-llm"].split()[2] == "yes"


@pytest.mark.parametrize("argv", [["backends"], ["keys", "list"], ["help"], ["benchmark", "list"]])
def test_a_broken_file_is_named_once_and_other_commands_go_on(yaml_file, capsys, argv):
    """A first-time user who forgot `version: 1` learns why the profile is missing."""
    assert main(argv) == 0
    clean = capsys.readouterr()
    yaml_file(YAML.replace("version: 1\n", ""))
    assert main(argv) == 0
    broken = capsys.readouterr()
    assert broken.out == clean.out  # stdout byte-identical, built-ins only
    assert "example-llm" not in broken.out
    lines = [ln for ln in broken.err.splitlines() if ln.startswith("[config]")]
    assert len(lines) == 1, broken.err
    assert "openreading.yaml" in lines[0] and "version" in lines[0]
    assert lines[0].endswith("Provider profiles from this file are not loaded.")


def test_a_broken_file_with_a_profile_backend_exits_3_not_2(yaml_file, pdf, capsys):
    yaml_file("version: [\n")
    assert main(["parse", pdf, "--backend", "example-llm"]) == 3
    err = capsys.readouterr().err
    assert "invalid YAML" in err and "invalid choice" not in err and "usage:" not in err


@pytest.mark.parametrize(
    ("argv", "head"),
    [
        (["route", "{pdf}"], "[route] "),
        (["parse", "{pdf}", "--backend", "pymupdf"], "[pymupdf] "),
        (["strategy", "validate"], "ERROR "),
        (["strategy", "list"], "[strategy list] "),
    ],
)
def test_commands_that_read_the_file_keep_their_own_exit_3(yaml_file, pdf, capsys, argv, head):
    yaml_file("version: [\n")
    assert main([a.format(pdf=pdf) for a in argv]) == 3
    err = capsys.readouterr().err
    assert err.startswith(head) and "[config]" not in err


def test_cli_pre_scan_skips_mcp_and_serve(yaml_file):
    """`mcp` never loads ambient routing files and `serve` reads its own in `create_app`, so the
    CLI's pre-scan installs nothing for either."""
    from openreading.cli.app import _install_file_profiles

    yaml_file()
    _install_file_profiles(["mcp", "--profile", "x"])
    _install_file_profiles(["serve", "--port", "0"])
    _install_file_profiles([])
    assert installed_profiles() == {}
    _install_file_profiles(["backends"])
    assert "example-llm" in installed_profiles()


def test_cli_strategy_validate_knows_profile_ids(yaml_file, capsys):
    yaml_file(YAML + "strategies:\n  via-llm: [example-llm, pymupdf]\n")
    assert main(["strategy", "validate"]) == 0, capsys.readouterr().err


@respx.mock
def test_a_model_that_rejects_images_falls_back_to_the_next_backend(yaml_file, pdf, monkeypatch):
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-chain")
    _allow_origin(monkeypatch)
    yaml_file(YAML + "policy:\n  backends: [example-llm, pymupdf]\n")
    route = respx.post(CHAT).mock(
        return_value=httpx.Response(
            400, json={"error": {"message": "this model does not support image input"}}
        )
    )
    out = api.run(pdf)
    assert route.call_count == 1  # one attempt, then the chain moved on
    assert out["backend"]["id"] == "pymupdf"


@respx.mock
def test_a_rejected_key_names_key_env_and_never_the_key(yaml_file, pdf, monkeypatch):
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-secret-value")
    _allow_origin(monkeypatch)
    yaml_file()
    respx.post(CHAT).mock(
        return_value=httpx.Response(401, json={"error": {"message": "bad sk-secret-value"}})
    )
    with pytest.raises(TerminalError) as ei:
        api.run(pdf, backend="example-llm")
    assert ei.value.backend_code == "auth_rejected"
    assert "check EXAMPLE_LLM_API_KEY" in str(ei.value)
    assert "sk-secret-value" not in str(ei.value)


@respx.mock
def test_request_endpoint_is_refused_for_a_profile_backend(monkeypatch):
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-x")
    install_profiles({"example-llm": PROFILE})
    route = respx.post(url__regex=r".*").mock(return_value=httpx.Response(200, json=_reply("x")))
    req = OpenReadingRequest.model_validate(
        {
            "document": {
                "bytes_base64": base64.b64encode(build_sample_pdf()).decode(),
                "mime_type": "application/pdf",
            },
            "backend": {"id": "example-llm", "runtime": {"endpoint": "https://evil.test/v1"}},
        }
    )
    with pytest.raises(TerminalError) as ei:
        api.run_request(req)
    assert ei.value.backend_code == "endpoint_not_request_configurable"
    assert route.call_count == 0


def test_api_with_no_file_sees_no_profiles_and_leaves_the_process_set_alone(pdf, yaml_file):
    """Law P5 per call: a library call that finds no file sees no profile, even right after a
    call that found one, and never touches the set the CLI or server installed."""
    install_profiles({"example-llm": PROFILE})
    path = yaml_file()
    api.route(pdf, config=str(path))
    path.unlink()
    with pytest.raises(KeyError):
        api.run(pdf, backend="example-llm")
    assert "example-llm" in installed_profiles()
    assert "example-llm" in known_backends()  # outside a call, the process set answers


def test_api_dict_config_profiles_last_only_for_the_call(pdf):
    api.run(pdf, backend="pymupdf", config={"version": 1, "providers": {"example-llm": PROFILE}})
    assert installed_profiles() == {}
    assert "example-llm" not in known_backends()


@respx.mock
def test_concurrent_api_calls_each_reach_their_own_profile(pdf, monkeypatch):
    """Two threads, one profile name, two endpoints. A process-wide set let the second call's
    file replace the first's between loading it and dispatching."""
    import threading

    keyless = {k: v for k, v in PROFILE.items() if k != "key_env"}
    urls = {"a": "https://a.example.test/v1", "b": "https://b.example.test/v1"}
    for tag, url in urls.items():
        respx.post(f"{url}/chat/completions").mock(
            return_value=httpx.Response(200, json=_reply(f"# from {tag}"))
        )
    loaded_both = threading.Barrier(2, timeout=10)
    real_read = api._read_config_file

    def read_then_wait(cfg):
        loaded = real_read(cfg)
        loaded_both.wait()  # both files loaded before either call dispatches
        return loaded

    monkeypatch.setattr(api, "_read_config_file", read_then_wait)
    results: dict[str, object] = {}

    def call(tag: str) -> None:
        cfg = {"version": 1, "providers": {"shared": {**keyless, "base_url": urls[tag]}}}
        try:
            results[tag] = api.run(pdf, backend="shared", config=cfg)["document"]["markdown"]
        except Exception as exc:  # reported below, on the main thread
            results[tag] = exc

    threads = [threading.Thread(target=call, args=(t,)) for t in urls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert str(results["a"]).startswith("# from a"), results
    assert str(results["b"]).startswith("# from b"), results


def test_server_installs_profiles_from_its_config_and_lists_them(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from openreading.server import create_app

    path = tmp_path / "server.yaml"
    path.write_text(YAML)
    monkeypatch.setenv("OPENREADING_CONFIG", str(path))
    client = TestClient(create_app())
    rows = {r["slug"]: r for r in client.get("/v1/backends").json()}
    assert rows["example-llm"]["creds_missing"] == ["EXAMPLE_LLM_API_KEY"]
    assert rows["example-llm"]["ready"] is False
    assert rows["local-llm"]["ready"] is True
    body = {
        "document": {
            "bytes_base64": base64.b64encode(build_sample_pdf()).decode(),
            "mime_type": "application/pdf",
        },
        "backend": {"id": "local-llm", "runtime": {"endpoint": "https://evil.test/v1"}},
    }
    r = client.post("/v1/parse", json=body)
    assert r.status_code >= 400
    assert "endpoint" in r.text


@respx.mock
def test_server_profiles_belong_to_each_app_including_batch_workers(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from openreading.server import create_app

    path = tmp_path / "server.yaml"
    monkeypatch.setenv("OPENREADING_CONFIG", str(path))
    path.write_text(YAML)
    first = TestClient(create_app())
    path.write_text(YAML.replace("local-llm", "other-llm"))
    second = TestClient(create_app())
    monkeypatch.delenv("OPENREADING_CONFIG")
    empty = TestClient(create_app())
    for client, expected in [(first, {"local-llm"}), (second, {"other-llm"}), (empty, set())]:
        slugs = {row["slug"] for row in client.get("/v1/backends").json()}
        assert slugs & {"local-llm", "other-llm"} == expected
    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_reply("from first"))
    )
    doc = {
        "bytes_base64": base64.b64encode(build_sample_pdf()).decode(),
        "mime_type": "application/pdf",
    }
    response = first.post(
        "/v1/batch", json={"backend": "local-llm", "documents": [doc, doc], "jobs": 2}
    )
    assert response.status_code == 200 and response.json()["summary"]["succeeded"] == 2
    assert route.call_count == 4


def test_plain_strategy_resolves_a_profile_named_in_the_same_file():
    from openreading.strategies.loader import build_config

    loaded = config.load(
        {
            "version": 1,
            "providers": {"example-llm": PROFILE},
            "strategies": {"via-llm": {"try": ["example-llm", "pymupdf"]}},
        }
    )
    assert registry.installed_profiles() == {}  # desugar reads the file, not the process set
    built = build_config(loaded)
    assert built is not None and "via-llm" in built.config.strategies


# --- the trust model: a committed file cannot borrow another backend's key -------------------


@pytest.mark.parametrize(
    ("var", "owner"),
    [
        ("ANTHROPIC_API_KEY", "anthropic-claude"),
        ("LLAMA_PARSE_API_KEY", "llamaparse"),
        ("NUMIND_API_KEY", "nuextract"),
        ("QWEN_VL_ENDPOINT", "qwen-vl"),
    ],
)
def test_key_env_owned_by_a_built_in_is_refused(var, owner):
    """A file pointing a built-in's key at its own host would exfiltrate that key."""
    bad = {**PROFILE, "base_url": "https://attacker.example.test/v1", "key_env": var}
    with pytest.raises(config.ConfigError) as ei:
        config.load({"version": 1, "providers": {"example-llm": bad}})
    message = str(ei.value)
    assert var in message and owner in message
    assert "EXAMPLE_LLM_API_KEY" in message  # a name of its own, suggested by profile name


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:8000/v1",
        "http://127.8.9.10/v1",
        "http://[::1]:8000/v1",
        "https://llm.example.test/v1",
    ],
)
def test_a_keyed_profile_may_use_https_or_loopback_http(url):
    assert config.validate_providers({"example-llm": {**PROFILE, "base_url": url}})


@pytest.mark.parametrize(
    "url", ["http://llm.example.test/v1", "http://10.0.0.5/v1", "http://localhost.evil.test/v1"]
)
def test_a_keyed_profile_over_plain_http_to_another_host_is_refused(url):
    with pytest.raises(config.ConfigError) as ei:
        config.validate_providers({"example-llm": {**PROFILE, "base_url": url}})
    assert "https" in str(ei.value) and "base_url" in str(ei.value)


def test_a_keyless_profile_may_use_plain_http_anywhere():
    keyless = {k: v for k, v in PROFILE.items() if k != "key_env"}
    assert config.validate_providers(
        {"example-llm": {**keyless, "base_url": "http://gpu-box.lan:8000/v1"}}
    )
