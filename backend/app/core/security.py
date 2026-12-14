"""Compatibility module matching the documented security.py layout."""
from app.core.auth import (  # noqa: F401
    current_user,
    hash_password,
    optional_user,
    require_roles,
    verify_password,
)
