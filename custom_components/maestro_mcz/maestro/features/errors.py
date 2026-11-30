"""Semantic operation failures; their UI representation belongs to the caller."""


class FeatureUnavailable(Exception):
    """The installation no longer supports a previously resolved operation."""
