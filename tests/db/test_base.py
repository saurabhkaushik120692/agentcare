"""Tests for the declarative Base and the project's model rules."""

import importlib

from sqlalchemy.orm import configure_mappers

from app.db.base import NAMING_CONVENTION, Base

# Import the models package so every model registers itself on Base. (A plain
# `import app.models` would look unused to the linters.)
importlib.import_module("app.models")


def test_metadata_uses_the_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING_CONVENTION


def test_every_relationship_uses_lazy_raise() -> None:
    """ADR 0002: related rows must be loaded explicitly (selectinload), never lazily.

    A lazy load in async code fails at runtime with MissingGreenlet, often far from
    the code that caused it. This test fails in CI instead, naming the relationship.
    """
    configure_mappers()

    offenders = [
        f"{mapper.class_.__name__}.{rel.key}"
        for mapper in Base.registry.mappers
        for rel in mapper.relationships
        if rel.lazy != "raise"
    ]

    assert offenders == []
