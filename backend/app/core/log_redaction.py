"""Keep auth tokens out of the logs.

Browsers cannot send headers on a WebSocket handshake, so our WS endpoints
(game sessions, duels, notifications, team projects, lab PCs) take the JWT
as ``?token=<jwt>``. uvicorn logs the full path, query included: WS
handshakes go to ``uvicorn.error`` ('"WebSocket /...?token=..." [accepted]')
and HTTP requests to ``uvicorn.access``. Without this filter every student's
JWT ends up readable in the systemd journal.

``install_log_redaction()`` runs when ``app.main`` is imported. uvicorn has
already applied its logging config by then, so the filters stick.
"""
import logging
import re

REDACTED = "***"

# ``token``, ``access_token``, ``refresh_token``... as a query parameter.
_TOKEN_PARAM = re.compile(r"([?&;][A-Za-z_]*token=)[^&;#\s\"']*", re.IGNORECASE)

_LOGGER_NAMES = ("uvicorn.error", "uvicorn.access")


def redact_tokens(text: str) -> str:
    return _TOKEN_PARAM.sub(lambda m: m.group(1) + REDACTED, text)


def _redact(value):
    if isinstance(value, str):
        return redact_tokens(value)
    return value


class RedactTokenFilter(logging.Filter):
    """Masks ``?token=`` values in a record's message and its args."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_tokens(record.msg)
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(_redact(a) for a in args)
        elif isinstance(args, dict):
            record.args = {k: _redact(v) for k, v in args.items()}
        return True


def install_log_redaction() -> None:
    for name in _LOGGER_NAMES:
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactTokenFilter) for f in logger.filters):
            logger.addFilter(RedactTokenFilter())
