"""Adapters that read approved institutional sources. Each source is isolated here."""
from app.connectors.base import Connector, SourceItem, SourceUnavailable  # noqa: F401
from app.connectors.intranet import IntranetConnector

CONNECTORS: dict[str, type[Connector]] = {IntranetConnector.key: IntranetConnector}

# Agreed sources that cannot run yet, shown to administrators with the reason.
UNAVAILABLE = (
    {"key": "aums", "name": "AUMS",
     "reason": "Every AUMS page needs a sign-in. An approved access method is required before a connector can be built."},
)
