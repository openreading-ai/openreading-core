"""Start the explicit local document profile; stdout contains MCP traffic only.

Exit 0 means normal transport closure, 2 means invalid configuration or missing extras,
and 130 means interruption. No environment variable selects roots or backend behavior.
The launcher supplies all configuration through arguments before accepting tool calls.
It skips dotenv and working-directory config discovery because an MCP client's directory is
arbitrary. --config PATH explicitly selects the file whose provider profiles it reports.
--keychain opts this process into keychain reads for its lifetime (openreading.credentials.use_keychain). Without it, no
code path in the process calls the keychain, so a desktop never sees an unlock dialog.
The serve library entry point also accepts a trusted service_factory and ImportExecution.
These Python-only hooks let a packager own external imports without model-selected code.
For example, its fixed child dispatch can reconstruct a validated destination snapshot.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openreading.artifacts.jobs import ImportExecution
    from openreading.artifacts.service import ArtifactService
    from openreading.mcp_server.selection import SelectionProvider

from openreading.adapters.docling_local.config import LocalDoclingConfig
from openreading.artifacts.limits import ArtifactError, DoclingLimits, ProfileConfig


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--keychain",
        action="store_true",
        help="also read keys saved with `openreading keys set` (default: environment only)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="openreading.yaml whose provider profiles this server reports (never ./openreading.yaml)",
    )
    parser.add_argument(
        "--document-response-bytes",
        type=int,
        default=1_000_000,
        help="complete-document delivery budget in serialized MCP bytes (default: 1000000)",
    )
    parser.add_argument(
        "--document-export-root",
        type=Path,
        help="trusted export directory (default: exports inside the private artifact store)",
    )
    parser.add_argument(
        "--profile",
        required=True,
        choices=["local-document-proof-v1", "local-document-proof-v2"],
        help="local extraction engine and retrieval profile",
    )
    parser.add_argument(
        "--profile-config",
        type=Path,
        help="closed Docling setup JSON with assets and optional operator limits",
    )
    parser.add_argument(
        "--input-root",
        required=True,
        type=Path,
        help="absolute directory granting access to document inputs",
    )
    parser.add_argument(
        "--artifact-root",
        required=True,
        type=Path,
        help="separate absolute directory retaining sources and evidence",
    )


def profile_config(args: argparse.Namespace) -> ProfileConfig:
    path = getattr(args, "profile_config", None)
    if getattr(args, "profile", "local-document-proof-v1") == "local-document-proof-v1":
        if path is not None:
            raise ArtifactError("configuration_required")
        return ProfileConfig(args.input_root, args.artifact_root)
    try:
        if path is None:
            raise ValueError
        with path.open("rb") as stream:
            data = stream.read(16385)
        if len(data) > 16384:
            raise ValueError
        value = json.loads(data)
        if not {
            "pages",
            "deadline_seconds",
            "worker_memory_bytes",
            "worker_idle_seconds",
            "docling",
        } <= set(value) or set(value) - {
            "pages",
            "deadline_seconds",
            "worker_memory_bytes",
            "worker_idle_seconds",
            "docling",
            "source_bytes",
            "extraction_bytes",
            "store_bytes",
        }:
            raise ValueError
        docling = LocalDoclingConfig.from_wire(value.pop("docling"))
        return ProfileConfig(args.input_root, args.artifact_root, DoclingLimits(**value), docling)
    except (OSError, ValueError, TypeError):
        raise ArtifactError("configuration_required") from None


async def serve(
    config: ProfileConfig,
    *,
    selection_provider: SelectionProvider | None = None,
    selection_timeout_seconds: float | None = 120,
    document_response_bytes: int = 1_000_000,
    document_export_root: Path | None = None,
    service_factory: Callable[[ProfileConfig], ArtifactService] | None = None,
    execution: ImportExecution | None = None,
) -> None:
    from openreading.artifacts.service import ArtifactService
    from openreading.mcp_server.backends import backends_report
    from openreading.mcp_server.session import serve as serve_session

    await serve_session(
        config,
        selection_provider=selection_provider,
        selection_timeout_seconds=selection_timeout_seconds,
        document_response_bytes=document_response_bytes,
        document_export_root=document_export_root,
        service_factory=service_factory or ArtifactService,
        execution=execution,
        # With an execution the configured Core server holds the keys, so this process's
        # environment would answer the wrong question.
        backends=backends_report if execution is None else None,
    )


def main(
    argv: list[str] | None = None,
    *,
    selection_provider: SelectionProvider | None = None,
    selection_timeout_seconds: float | None = 120,
) -> int:
    parser = argparse.ArgumentParser(
        description="Serve bounded local document evidence over stdio MCP."
    )
    arguments(parser)
    args = parser.parse_args(argv)
    return launch(
        args,
        selection_provider=selection_provider,
        selection_timeout_seconds=selection_timeout_seconds,
    )


@contextmanager
def _restoring(previous: bool) -> Iterator[None]:
    """Hand the keychain opt-in back when serving ends, so an in-process caller starts clean."""
    from openreading.credentials import use_keychain

    try:
        yield
    finally:
        use_keychain(previous)


def launch(
    args: argparse.Namespace,
    *,
    selection_provider: SelectionProvider | None = None,
    selection_timeout_seconds: float | None = 120,
) -> int:
    if os.name != "posix":
        print(
            "The local MCP profile requires a POSIX platform; Windows is not supported.",
            file=sys.stderr,
        )
        return 2
    try:
        import anyio

        from openreading.cli.app import _terminate_as_interrupt
        from openreading.mcp_server.delivery import validate_delivery_config
        from openreading.mcp_server.selection import validate_selection_timeout

        budget = getattr(args, "document_response_bytes", 1_000_000)
        export_root = getattr(args, "document_export_root", None)
        try:
            validate_delivery_config(budget, export_root)
            validate_selection_timeout(selection_timeout_seconds)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2

        from openreading.adapters.registry import install_profiles
        from openreading.config import ConfigError
        from openreading.config import load as load_config

        explicit = getattr(args, "config", None)
        if explicit is not None:
            try:
                loaded = load_config(explicit)
                install_profiles(loaded.profiles_for() if loaded is not None else None)
            except ConfigError as error:
                print(str(error), file=sys.stderr)
                return 2
        if not args.input_root.is_absolute() or not args.artifact_root.is_absolute():
            raise ArtifactError("configuration_required")
        try:
            args.input_root = args.input_root.resolve()
            args.artifact_root = args.artifact_root.resolve()
            config = profile_config(args)
        except (OSError, RuntimeError):
            raise ArtifactError("configuration_required") from None
        from openreading.credentials import use_keychain

        previous = use_keychain(bool(getattr(args, "keychain", False)))
        with _terminate_as_interrupt(), _restoring(previous):
            from functools import partial

            operation = (
                serve
                if selection_provider is None
                and selection_timeout_seconds == 120
                and budget == 1_000_000
                and export_root is None
                else partial(
                    serve,
                    selection_provider=selection_provider,
                    selection_timeout_seconds=selection_timeout_seconds,
                    document_response_bytes=budget,
                    document_export_root=export_root,
                )
            )
            anyio.run(operation, config)
        return 0
    except ImportError:
        print(
            "Install openreading[agent,pymupdf] for v1 or openreading[agent,docling-local] for v2.",
            file=sys.stderr,
        )
        return 2
    except ArtifactError as error:
        print(error.envelope().error.message, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
