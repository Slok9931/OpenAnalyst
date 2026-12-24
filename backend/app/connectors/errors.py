class ConnectorError(Exception):
    """The message is safe to show. It never holds a password or a driver's own text."""


class SourceTooLargeError(ConnectorError):
    pass
