"""ASGI entrypoint."""

from arxivstream.api.app import create_app
from arxivstream.observability.logging import configure_logging

configure_logging()
app = create_app()
