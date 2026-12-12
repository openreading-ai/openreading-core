"""Resolve installed readers independently of the YAML that selects a model.

Environment variables this module reads
--------------------------------------
OPENREADING_CLI_RECIPES names an optional absolute path to operator-supplied YAML.
Only an exported value counts because a checkout can supply its own dotenv file.
For example, an executable that takes the task on stdin and returns the final
Markdown or JSON object on stdout can use this entry:

    office-reader:
      executable: /opt/readers/office
      args: [read, --model, '{model}']
      effort_args: [--effort, '{effort}']

Give the recipe a unique tool name such as `office-reader`. The bundled names
`codex` and `claude-code` are reserved. Set `tool: office-reader` in a
`kind: local-cli` profile and choose a model there. Use an absolute executable
path and keep `{model}` as its own argument. The default transport reads the
final answer from standard output. Send diagnostics to standard error.

The prompt names the staged document relative to the program's working directory.
An operator who registers a program also chooses its sandbox and authentication.
"""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from openreading.credentials import dotenv_loaded_names


class Recipe(BaseModel):
    """A process invocation whose argument boundaries survive model substitution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    executable: str
    args: tuple[str, ...]
    transport: Literal["codex", "claude", "stdout"] = "stdout"
    effort_args: tuple[str, ...] = ()
    schema_args: tuple[str, ...] = ()
    version_args: tuple[str, ...] = ()
    status_args: tuple[str, ...] = ()


def _read(path: Path) -> dict:
    import yaml

    try:
        recipes = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError("Cannot read the CLI recipe file as YAML.") from exc
    if not isinstance(recipes, dict):
        raise ValueError("The CLI recipe file must map names to programs.")
    return recipes


@cache
def builtins() -> dict[str, Recipe]:
    return {
        name: Recipe.model_validate(options)
        for name, options in _read(Path(__file__).with_name("recipes.yaml")).items()
    }


def recipe_for(tool: str) -> Recipe:
    recipes = builtins()
    key = "OPENREADING_CLI_RECIPES"
    path = os.environ.get(key)
    if path and key not in dotenv_loaded_names():
        if not Path(path).is_absolute():
            raise ValueError(f"Export an absolute file path for {key}.")
        custom = _read(Path(path))
        if custom.keys() & recipes.keys():
            raise ValueError("A custom CLI recipe cannot replace a bundled program.")
        if tool in custom:
            try:
                recipe = Recipe.model_validate(custom[tool])
            except ValueError as exc:
                raise ValueError(f"Check the arguments for {tool} in {key}.") from exc
            if not Path(recipe.executable).is_absolute() or "{model}" not in recipe.args:
                raise ValueError("Provide an absolute executable and a separate {model} argument.")
            return recipe
    if tool not in recipes:
        raise ValueError(
            f"Unknown CLI recipe {tool!r}. Choose an installed reader or export {key}."
        )
    return recipes[tool]
