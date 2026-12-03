"""Expose the local DXF reader through Core's adapter catalog.

Install the ezdxf extra to read drawing entities without a model or credentials.
The catalog can load the descriptor without importing the optional CAD library.
"""

from openreading.adapters.ezdxf.adapter import EzdxfAdapter

__all__ = ["EzdxfAdapter"]
