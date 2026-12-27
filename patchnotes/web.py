"""Small helpers for the read API of the sites."""
from flask import request

from .db import Invalid


def int_arg(name, default):
    try:
        value = int(request.args.get(name, default))
        if abs(value) > 2**53:  # more than SQLite and JSON can hold
            raise ValueError
        return value
    except ValueError:
        raise Invalid(f"{name} must be a whole number") from None
