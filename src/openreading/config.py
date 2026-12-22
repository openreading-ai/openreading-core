"""Read and validate the one `openreading.yaml` configuration file.

A backend reads a document through a library, an installed command or a service.
A policy lists the default backends in the order you want them tried.
Set `policy.backends` in `openreading.yaml`. An invalid policy stops the CLI with exit 3
before it contacts a reader.

Nine keys came before it, five of them compliance constraints core enforced against a per-vendor
table it could not verify. They are gone, and `backends` is what replaced them: an operator who
cares about compliance already knows which vendors they hold agreements with, and core holds no
fact it cannot verify.

Provider profiles
-----------------
A provider profile is a named backend you define in this file. The optional
`providers:` block maps each name to an endpoint or an installed CLI.
Use `openreading setup --provider` to choose a local program and enter its model.
Two profiles can select different models for the same program.

    version: 1
    providers:
      openrouter-gpt:
        kind: openai-compatible
        base_url: https://openrouter.ai/api/v1
        model: openai/gpt-5.1
        key_env: OPENROUTER_API_KEY       # the variable NAME, never the key
      local-vision:
        kind: openai-compatible
        base_url: http://localhost:11434/v1
        model: qwen3.5:27b
        reasoning_effort: none            # optional when the endpoint supports it
        pdf_dpi: 200                      # optional, default 150
        timeout_s: 1800                   # optional, default 300
      codex-read:
        kind: local-cli
        tool: codex
        model: gpt-5.4
      claude-read:
        kind: local-cli
        tool: claude-code
        model: claude-opus-5-5
        reasoning_effort: high
    policy:
      backends: [openrouter-gpt, pymupdf]

A `local-cli` profile requires `tool` and `model`. The bundled tools `codex` and `claude-code`
launch `codex` and `claude`, respectively. Choose a model ID or alias that the installed CLI accepts.
Model names must be printable, with no leading hyphen or surrounding whitespace.
The program manages its own sign-in, tools, permissions and model service. A read can incur charges.
On a direct read, `parse --effort high` overrides `reasoning_effort` for every file in the run.
Omit both settings to leave the program's effort setting alone.
Outside strategies, `timeout_s` defaults to 300 seconds per document and accepts 1 through 86400.
A strategy supplies its own deadline. Its outer limit defaults to 120 seconds per document.
Set top-level `limits: {max_duration_per_doc: 10m}` to give a sequential strategy more time.

Direct selection names the profile with `--backend` or Python's `backend=`.
For example, `parse --backend claude-read --model opus` overrides the installed reader's model for one run.
The file keeps its original values. Without a saved profile, `parse` accepts `--backend claude` or
`--backend codex` with an explicit `--model ID` and builds a temporary profile in memory.
For chains and strategies, provide `--config`, Python's `config=` or an exported `OPENREADING_CONFIG`.
The HTTP server requires an explicit deployment file and `allow_http: true` for each CLI profile.
A CLI profile cannot set command arguments or an executable path. A trusted operator can register a
command through `openreading.adapters.local_cli.recipes`.

For an endpoint, `kind`, `base_url` and `model` are required. `reasoning_effort` is optional and follows the
endpoint default when omitted. Choose `pdf_renderer: pdfium` to rasterize with pypdfium2 and Pillow instead of the default PyMuPDF.
`pdf_dpi` accepts integer targets from 72 through 600.
For targets above 150, oversized pages use the highest resolution that fits within 32 megapixels.
`timeout_s` is how many seconds one chat call may take, an integer from 1 through 86400.
A slow local model writing a long JSON reply can need far more than the 300 second default.
`base_url` must be an `http` or `https` URL with a host and no user or password in it,
because this file is committed. The scheme is lowercase, as the schema pattern requires, and a
Python mapping is held to the same rule as a file. `key_env` must be an uppercase variable name outside the
`OPENREADING_` prefix, which belongs to operator settings. Absent, the endpoint is called with no
key. The name is a backend id, so it follows the built-in slug shape (`openrouter-gpt`, lowercase
and hyphenated).

`openreading.yaml` is operator configuration, and it often arrives with a repository you cloned.
For an OpenAI-compatible profile, a saved key is bound to the configured endpoint origin.
Four rules stop a committed file from sending your key to a host its author chose.

- A profile can never name a variable a built-in backend declares, such as `ANTHROPIC_API_KEY`.
- A profile with `key_env` must use `https`, unless its host is `localhost`, `127.0.0.0/8` or
  `::1`, so no key travels in clear text.
- A remote profile reads `key_env` from the environment or `.env` only when the operator lists
  its origin in `OPENREADING_PROVIDER_ORIGINS`. Without that, a profile naming `GITHUB_TOKEN` with
  its author's `base_url` would receive the token your shell exports. The list counts only when
  your shell or service environment exports it. A `.env` file that sets it is ignored, because
  the repository that ships this file can ship a `.env` too.
- A key saved in the keychain for a profile sits under the account `<VAR>@<origin>`, and a
  profile reads only the account for its own origin. Two profiles that share `key_env` for two
  hosts therefore never share a saved key.

`openreading.credentials` enforces the last two, at the one place every key is read.

A name that shadows a built-in backend id is a `ConfigError`, exit 3 on the CLI. Letting a file
replace `pymupdf` would make one id mean two backends depending on the folder you ran from. A
`strategy:` prefix is refused for the same reason, since it names a strategy and never a backend.
`validate_providers` holds every one of these checks, so a mapping built in Python is refused
exactly where a file is. `openreading.adapters.registry` turns the validated block into
backends before dispatch: the CLI and MCP launcher install their process profiles, each HTTP app scopes
its deployment snapshot per request, and each Python API call scopes its own configuration.

Discovery order (first hit wins; sources are NEVER merged):
  1. an explicit path or an inline dict — CLI `--config PATH`, Python `openreading.run(config=…)`;
  2. the `OPENREADING_CONFIG` environment variable;
  3. `./openreading.yaml` (or `./openreading.yml`) in the working directory — CLI and Python only.

`discover()` takes `allow_cwd`. The server (`openreading serve`) passes `False` and never sniffs
its working directory, because a stray file must not change a long-running process's default
chain. `load()` returns `None` when nothing is found anywhere, which is the "no
file, no policy" path. A found-but-broken file raises `ConfigError`: a config you asked for and
that cannot load is an error, never a silent fall-through.

Environment variables this module reads
---------------------------------------
- `OPENREADING_CONFIG` — an explicit path to `openreading.yaml`, precedence step 2. Unset, or set
  to the EMPTY string, which `discover()` treats as unset: fall through to the working-directory
  probe where that is allowed, else no file and no policy. Set non-empty but not pointing at a
  file: `ConfigError`. Every command reads it, not only strategy runs.

Laws
----
Each law names the failure it prevents. P1 to P3 are held by the surfaces above this module, and
P4 to P6 by this one.

- **P1. One file.** `openreading.yaml` is the only file a person writes, and its `policy:` block
  is the only place a policy is spelled. Failure prevented: two documents describing one grammar
  in two syntaxes, and a reader concluding one of them is wrong.
- **P2. No hand-written JSON input.** JSON remains as output, as the wire, and as the schema
  language. Nothing a person authors is JSON. Failure prevented: a policy file with no schema
  behind it, which is what the removed `--policy` flag took.
- **P3. A policy names the backends, and it is not a gate.** The file is where the chain for a
  deployment's strategies and automation is written down, so a scheduled run and a fresh clone
  reach the same backends in the same order with no flag. A caller who names a backend explicitly
  gets it, list or no list; the server's API-key scope is the boundary for the case where the
  caller and the operator are two different people. It used to name a requirement instead,
  and the descriptor met it or did not. Every one of those requirements was a claim about a vendor
  core could not check, so being wrong excluded a backend the operator believed was included and
  the run succeeded anyway. A list of ids is a statement core can honour exactly, forever, with no
  table to rot. A strategy may still name another backend explicitly.
- **P4. Defaults compose deterministically.** `apply()` validates and combines default chains
  before routing. A named backend bypasses the default. Server API-key scope remains independent.
- **PF2. A public call is safe on its own.** `apply()`, `router_config()` and
  `strategies.compile_strategy` enforce the policy they are handed without relying on an earlier
  loader call, and validate a mapping into `openreading.types.policy.Policy` before reading a
  field. The schema guards file text; only this guards a dict a caller built in Python, where
  `bool("false")` is `True` and `frozenset("aws-textract")` is a set of characters.
- **PF3. Resume compares the policy as written, not only its effect.** The ledger stores the
  request after this fold, so removing a restriction from the file used to leave the stored request
  carrying it and the run identity unchanged. `prune._compute_config_hash` folds in the block as
  written, so adding and removing both refuse the resume.
- **P5. No file is byte-identical to today.** A directory with no `openreading.yaml` and no
  `OPENREADING_CONFIG` routes exactly as it did before this module existed, because `load()`
  returns `None` and `apply()` hands the request straight back. Failure prevented: a silent change
  to every user who never wrote a file.
- **P6. Reading the file never imports the engine.** Nothing here imports
  `openreading.strategies`, which imports its engine, its loader, prune and validate at package
  import. Failure prevented: a `parse --backend pymupdf` that finds a file holding only a
  `policy:` block paying for a package it never runs. `tests/test_config.py` and guardrail T10 in
  `tests/test_strategy_surface.py` are the proof.

Relatives: `openreading.strategies.loader` builds the `StrategyConfig` from the mapping this
module returns and owns everything about strategies. `openreading.router.compliance` owns
`RouterConfig` and default-chain semantics. `openreading.api` calls
`load()` and then `apply()` before it dispatches anything.
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from openreading import schemas
from openreading.router.compliance import RouterConfig
from openreading.types.policy import Policy, coerce_policy
from openreading.types.request import OpenReadingRequest

_ENV_VAR = "OPENREADING_CONFIG"
_DEFAULT_FILENAME = "openreading.yaml"
_ALT_FILENAME = "openreading.yml"

# The `policy:` block supplies a default backend chain for callers that name no backend.

# The shapes a `providers:` entry may take. The slug pattern is the one new built-ins follow
# (`scripts/new_adapter.py`), and the variable pattern is the conventional environment shape.
_PROVIDER_KINDS = frozenset({"openai-compatible"})
_PROVIDER_KEYS = frozenset(
    {
        "kind",
        "base_url",
        "model",
        "key_env",
        "reasoning_effort",
        "pdf_dpi",
        "pdf_renderer",
        "timeout_s",
    }
)
_REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")
_PROVIDER_REQUIRED = ("kind", "base_url", "model")
# Every pattern here is applied with `fullmatch`, because `match` lets `$` end before a final
# newline and `https://x.example/v1\n` passed.
_PROFILE_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
# The schema's own `base_url` pattern, so a Python mapping and a file refuse alike. `urlsplit`
# lowercases the scheme, so without this `HTTPS://...` passed here and failed at first use.
_BASE_URL_RE = re.compile(r"^https?://[^\s]+$")
_STRATEGY_PREFIX = "strategy:"


class ConfigError(ValueError):
    """An `openreading.yaml` that cannot be loaded: not found (explicit path), unparseable, or
    invalid against the grammar. Carries a human-readable message that locates the problem."""


@dataclass(frozen=True)
class LoadedFile:
    """One successfully loaded `openreading.yaml`, before anything interprets it.

    `raw` is the schema-valid mapping as written, before the Plain dialect is desugared, so the
    strategy loader and this module see the same bytes. `policy` is the `policy:` sub-dict, or
    `None` when the file carries no block. `path` is `None` for a dict passed to `load()`, which
    has no file behind it. `source_hash` is the sha256 of the file text, distinct from the
    canonical `config_hash` the strategy engine stamps on a response.
    """

    raw: dict
    policy: dict | None
    path: Path | None
    source_hash: str
    discovered: bool = False

    def profiles_for(self, *named: str | None, http: bool = False) -> dict:
        """A project checkout cannot silently select an installed program and its sign-in."""
        return {
            name: profile
            for name, profile in self.providers.items()
            if profile["kind"] != "local-cli"
            or ((not self.discovered or name in named) and (not http or profile.get("allow_http")))
        }

    @property
    def providers(self) -> dict:
        """The file's `providers:` block, validated at load, or `{}` when it has none."""
        return dict(self.raw.get("providers") or {})

    @property
    def content_hash(self) -> str:
        """sha256 over the CANONICAL parsed mapping, so reordering keys or changing indentation
        does not change it. `source_hash` is the file's bytes and answers "is this the same
        text"; this answers "is this the same configuration", which is what an artifact identity
        or a resume comparison actually means."""
        canonical = json.dumps(self.raw, sort_keys=True, separators=(",", ":"), default=str)
        return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def discover(
    explicit: str | os.PathLike[str] | None = None, *, allow_cwd: bool = True
) -> Path | None:
    """Return the config path per the discovery order, or None. `allow_cwd=False` (the server)
    skips the working-directory probe so a stray file can never change a long-running service."""
    if explicit is not None:
        p = Path(explicit)
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        return p
    env = os.environ.get(_ENV_VAR)
    if env:
        p = Path(env)
        if not p.is_file():
            raise ConfigError(f"{_ENV_VAR}={env} does not point at a file")
        return p
    if allow_cwd:
        for name in (_DEFAULT_FILENAME, _ALT_FILENAME):
            p = Path.cwd() / name
            if p.is_file():
                return p
    return None


def parse(text: str, *, source: str = "<string>") -> dict:
    """Parse and schema-validate config text into the raw mapping it declares.

    Uses `yaml.safe_load` only (D-v3-1), so a config file can never construct arbitrary Python
    objects and a `!!python/object/apply` tag raises `ConfigError`. `pyyaml` (MIT) is imported
    lazily, so a run that finds no file never pays for the import. Errors locate by node path
    (`strategies.cheap.steps[0].escalate_if`), not line number: `safe_load` discards source marks,
    and a mark-preserving loader was judged not worth it (D-v3-8).
    """
    import yaml  # lazy — only when a config is actually loaded

    # A named stream, not the bare string: PyYAML's Reader labels a `str` input
    # `<unicode string>`, so a syntax error's own location contradicted the filename this
    # message already printed.
    stream = io.StringIO(text)
    stream.name = source
    try:
        raw = yaml.safe_load(stream)
    except yaml.YAMLError as exc:  # malformed YAML
        raise ConfigError(f"{source}: invalid YAML. {exc}") from exc
    return _validated_mapping(raw, source=source)


def _validated_mapping(raw: Any, *, source: str) -> dict:
    """Shape-check and schema-check one already-parsed document. Shared by the file path and the
    dict path so a mapping Python passes inline is refused exactly where a file is."""
    if raw is None:
        raise ConfigError(f"{source}: empty config file")
    if not isinstance(raw, dict):
        raise ConfigError(f"{source}: top level must be a mapping, got {type(raw).__name__}")
    try:
        schemas.validate_strategy_config(raw)
    except Exception as exc:  # jsonschema.ValidationError (or a schema error)
        raise ConfigError(f"{source}: {_format_schema_error(exc)}") from exc
    if "providers" in raw:
        validate_providers(raw["providers"], source=source)
    return raw


def validate_providers(block: Any, *, source: str = "<providers>") -> dict[str, dict[str, Any]]:
    """Check a `providers:` block and return a copy of it, or raise `ConfigError` naming the node.

    The schema covers file text, and this covers what a schema cannot: the built-in shadow rule.
    It also repeats every shape check, because a mapping built in Python reaches no schema (law
    PF2). The built-in ids are read from `openreading.adapters.registry` only when the block is
    non-empty, so a file without profiles never imports the adapter catalog from here.
    """
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ConfigError(f"{source}: invalid config at 'providers': must be a mapping")
    builtins: frozenset[str] = frozenset()
    owned: dict[str, str] = {}
    if block:
        from openreading.adapters.registry import BUILTIN_ADAPTERS

        builtins = frozenset(BUILTIN_ADAPTERS)
        owned = _builtin_env_owners(BUILTIN_ADAPTERS)
    out: dict[str, dict[str, Any]] = {}
    for name, profile in block.items():
        at = f"providers/{name}"
        if not isinstance(name, str) or name.startswith(_STRATEGY_PREFIX):
            raise ConfigError(
                f"{source}: invalid config at '{at}': a profile name is a backend id, and the "
                f"'{_STRATEGY_PREFIX}' prefix names a strategy"
            )
        if not _PROFILE_NAME_RE.fullmatch(name):
            raise ConfigError(
                f"{source}: invalid config at '{at}': a profile name must be lowercase and "
                "hyphenated, such as 'openrouter-gpt'"
            )
        if name in builtins:
            raise ConfigError(
                f"{source}: invalid config at '{at}': {name!r} is a built-in backend id. Rename "
                "the profile, because one id cannot name two backends"
            )
        out[name] = _validated_profile(profile, at=at, source=source, owned=owned, name=name)
    return out


def _builtin_env_owners(adapters: dict[str, Any]) -> dict[str, str]:
    """Every variable a built-in backend declares, credential or config, mapped to the first
    backend id that declares it."""
    owners: dict[str, str] = {}
    for slug, factory in adapters.items():
        descriptor = factory().descriptor
        names = [field.env for field in (*descriptor.credentials_spec, *descriptor.config_spec)]
        for group in (*names, *descriptor._sdk_endpoint_envs, descriptor._sdk_config_envs):
            for env in group:
                owners.setdefault(env, slug)
    return owners


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _validated_profile(
    profile: Any, *, at: str, source: str, owned: dict[str, str], name: str
) -> dict[str, Any]:
    def refuse(where: str, why: str) -> ConfigError:
        return ConfigError(f"{source}: invalid config at '{where}': {why}")

    if not isinstance(profile, dict):
        raise refuse(at, "a provider profile must be a mapping")
    if profile.get("kind") == "local-cli":
        from openreading.adapters.local_cli.recipes import recipe_for

        try:
            schemas.validate_strategy_config({"version": 1, "providers": {name: profile}})
        except Exception as exc:
            raise refuse(at, _format_schema_error(exc)) from exc
        model = profile["model"]
        if not model.isprintable() or model != model.strip():
            raise refuse(f"{at}/model", "provide a printable model name without surrounding spaces")
        # A regex ending in $ can also match before a final newline.
        if "reasoning_effort" in profile and not profile["reasoning_effort"].isprintable():
            raise refuse(f"{at}/reasoning_effort", "provide a printable effort level")
        try:
            recipe = recipe_for(profile["tool"])
        except ValueError as exc:
            raise refuse(f"{at}/tool", str(exc)) from exc
        if "reasoning_effort" in profile and not recipe.effort_args:
            raise refuse(at, "this CLI recipe has no reasoning effort option")
        return dict(profile)
    unknown = sorted(str(k) for k in profile if k not in _PROVIDER_KEYS)
    if unknown:
        raise refuse(
            at,
            f"unknown key(s) {', '.join(unknown)}. A profile takes {', '.join(sorted(_PROVIDER_KEYS))}",
        )
    for key in _PROVIDER_REQUIRED:
        if key not in profile:
            raise refuse(at, f"{key!r} is required")
    if profile["kind"] not in _PROVIDER_KINDS:
        raise refuse(f"{at}/kind", "choose 'openai-compatible' or 'local-cli'")
    base_url = profile["base_url"]
    if not isinstance(base_url, str):
        raise refuse(f"{at}/base_url", "must be an http or https URL")
    if not _BASE_URL_RE.fullmatch(base_url):
        raise refuse(f"{at}/base_url", "must be an http or https URL")
    try:
        parts = urlsplit(base_url)
        _ = parts.port  # a non-numeric port raises here, not on the first request
    except ValueError:
        raise refuse(f"{at}/base_url", "must be an http or https URL with a host") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise refuse(f"{at}/base_url", "must be an http or https URL with a host")
    if parts.username is not None or parts.password is not None:
        raise refuse(
            f"{at}/base_url",
            "must not carry a user or password. Name the key with key_env instead",
        )
    model = profile["model"]
    if not isinstance(model, str) or not model.strip():
        raise refuse(f"{at}/model", "must be a non-empty model id")
    if "reasoning_effort" in profile and profile["reasoning_effort"] not in _REASONING_EFFORTS:
        raise refuse(f"{at}/reasoning_effort", f"choose one of {', '.join(_REASONING_EFFORTS)}")
    if profile.get("pdf_renderer", "pymupdf") not in ("pymupdf", "pdfium"):
        raise refuse(f"{at}/pdf_renderer", "choose pymupdf or pdfium")
    if "pdf_dpi" in profile and (
        type(profile["pdf_dpi"]) is not int or not 72 <= profile["pdf_dpi"] <= 600
    ):
        raise refuse(f"{at}/pdf_dpi", "must be an integer from 72 through 600")
    # The day-long ceiling catches a value written in milliseconds, such as 1800000.
    if "timeout_s" in profile and (
        type(profile["timeout_s"]) is not int or not 1 <= profile["timeout_s"] <= 86400
    ):
        raise refuse(f"{at}/timeout_s", "must be a whole number of seconds from 1 through 86400")
    key_env = profile.get("key_env")
    if key_env is not None:
        if not isinstance(key_env, str) or not _ENV_NAME_RE.fullmatch(key_env):
            raise refuse(
                f"{at}/key_env",
                "must be an environment variable NAME such as OPENROUTER_API_KEY, never a key",
            )
        if key_env.startswith("OPENREADING_"):
            raise refuse(
                f"{at}/key_env",
                "the OPENREADING_ prefix belongs to operator settings, so it cannot name a key",
            )
        if key_env in owned:
            own = name.replace("-", "_").upper() + "_API_KEY"
            raise refuse(
                f"{at}/key_env",
                f"{key_env} belongs to the built-in backend {owned[key_env]}, so a profile "
                f"cannot reuse it. Pick a name of its own, such as {own}",
            )
        if parts.scheme != "https" and not _is_loopback(parts.hostname):
            raise refuse(
                f"{at}/base_url",
                "a profile with key_env must use https, because plain http would send the key "
                "in clear text. Plain http is allowed only for localhost, 127.0.0.0/8 and ::1",
            )
    return dict(profile)


def load(
    config: str | os.PathLike[str] | dict | LoadedFile | None = None, *, allow_cwd: bool = True
) -> LoadedFile | None:
    """Discover, read and validate `openreading.yaml`, or return None when there is no file.

    `config` is a path, a dict of the file's own shape, an already-loaded snapshot, or None to run
    the discovery order. A dict
    is validated exactly as file text is, under the source name `<dict>`, so a shape refused from
    a file is refused from Python. Raises `ConfigError` for a file that will not parse or fails
    the schema, a `policy:` block that is not a policy included.
    """
    if isinstance(config, LoadedFile):
        # A snapshot handed back in. `run_batch` reads the file once, before intake, and passes
        # the result to every item, so a file edited while a batch runs cannot make one document
        # travel under a policy its siblings never saw (law PF4).
        return config
    if config is not None and not isinstance(config, str | os.PathLike | dict):
        # Without this the value reaches `Path()`, which raises a bare TypeError naming neither
        # the argument nor what it should have been.
        raise ConfigError(
            f"config must be a path or a mapping of the openreading.yaml shape, got "
            f"{type(config).__name__}"
        )
    if isinstance(config, dict):
        # A dict has no bytes of its own, so the hash comes from a canonical rendering of it. Two
        # callers who wrote the same keys in a different order get the same provenance.
        text = json.dumps(config, sort_keys=True, default=str)
        raw = _validated_mapping(config, source="<dict>")
        path = None
        source_hash = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    else:
        path = discover(config, allow_cwd=allow_cwd)
        if path is None:
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            # A file the process cannot open is the same class of problem as one that will not
            # parse. Left bare it reaches the surfaces as a raw PermissionError and exits 1 with a
            # traceback, which tells the reader nothing about which file was meant.
            raise ConfigError(f"cannot read config file {path}: {exc.strerror or exc}") from exc
        raw = parse(text, source=str(path))
        source_hash = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    from openreading.credentials import dotenv_loaded_names

    discovered = config is None and (
        not os.environ.get(_ENV_VAR) or _ENV_VAR in dotenv_loaded_names()
    )
    return LoadedFile(
        raw=raw, policy=raw.get("policy"), path=path, source_hash=source_hash, discovered=discovered
    )


def apply(
    req: OpenReadingRequest, policy: Policy | dict | None, base: RouterConfig
) -> tuple[OpenReadingRequest, RouterConfig]:
    """Union the file's `policy:` block into one request and one router configuration (law P4).

    Called once per request, before dispatch, on every path. Idempotent, so a request that already
    carries the file's values is unchanged by a second call. Returns the request untouched and the
    base configuration unchanged when there is no policy, which is what keeps a directory with no
    file byte-identical to every release before this one (law P5). A mapping is validated into a
    `Policy` first, so a caller who never went through a file gets the same refusals a file gets
    (law PF2).
    """
    policy = coerce_policy(policy)
    if policy is None:
        return req, base
    return req, merge_router_config(base, policy)


def router_config(policy: Policy | dict | None) -> RouterConfig:
    """The file's `backends` allow-list as a `RouterConfig`.

    A mapping is validated into a `Policy` first (law PF2), so a caller who never went through a
    file gets the same refusals a file gets. `None` and an absent list mean no restriction from
    this source; an EMPTY list permits nothing, which is deliberate and is the fail-closed
    direction the compliance keys used to hold.
    """
    policy = coerce_policy(policy)
    if policy is None:
        return RouterConfig()
    return RouterConfig(backends=None if policy.backends is None else tuple(policy.backends))


def merge_router_config(base: RouterConfig, policy: Policy | dict | None) -> RouterConfig:
    """Fold the file's `backends` allow-list into the RouterConfig.

    Every source of an allow-list INTERSECTS; none widens. A caller's own list and the file's are
    both restrictions, so the effective set is what both permit, and an empty list from either
    permits nothing. `replace` rather than a fresh RouterConfig, so a field this fold does not
    name carries forward instead of silently resetting to its default.
    """
    policy = coerce_policy(policy)
    if policy is None or policy.backends is None:
        return base
    incoming = tuple(policy.backends)
    if base.backends is None:
        return replace(base, backends=incoming)
    # Intersect, keeping the base's order: the narrower of two restrictions is what survives.
    keep = set(incoming)
    return replace(base, backends=tuple(b for b in base.backends if b in keep))


def _format_schema_error(exc: Exception) -> str:
    """Render a jsonschema ValidationError with its instance path, else str()."""
    path = getattr(exc, "absolute_path", None)
    message = getattr(exc, "message", None) or str(exc)
    if path:
        loc = "/".join(str(p) for p in path)
        return f"invalid config at '{loc}': {message}"
    return f"invalid config: {message}"
