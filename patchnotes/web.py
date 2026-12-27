"""Small helpers for the read API of the sites."""
from flask import request

from .db import Invalid


def int_arg(name, default):
    try:
        return int(request.args.get(name, default))
    except ValueError:
        raise Invalid(f"{name} must be a whole number") from None
