"""Tokens in WebSocket query strings must never reach the logs.

Browsers cannot set headers on a WebSocket handshake, so our WS endpoints
take the JWT as ``?token=``. uvicorn logs the full path (with the query)
for every WS handshake on ``uvicorn.error`` and for every HTTP request on
``uvicorn.access``, which put raw student JWTs into the prod journal.
"""
import logging

import pytest

from app.core.log_redaction import (
    REDACTED,
    RedactTokenFilter,
    install_log_redaction,
    redact_tokens,
)


def _record(msg, args, name="uvicorn.error"):
    return logging.LogRecord(name, logging.INFO, __file__, 1, msg, args, None)


class TestRedactTokens:
    def test_masks_token_query_value(self):
        assert redact_tokens("/ws?token=abc") == f"/ws?token={REDACTED}"

    def test_keeps_other_params(self):
        out = redact_tokens("/ws?room=5&token=abc&lang=uz")
        assert out == f"/ws?room=5&token={REDACTED}&lang=uz"

    @pytest.mark.parametrize("name", ["access_token", "refresh_token", "TOKEN"])
    def test_masks_token_like_param_names(self, name):
        assert "abc" not in redact_tokens(f"/x?{name}=abc")

    def test_leaves_paths_without_token_alone(self):
        assert redact_tokens("/api/v1/tokens/5?page=2") == "/api/v1/tokens/5?page=2"


class TestFilter:
    def test_websocket_handshake_line_is_masked(self):
        rec = _record(
            '%s - "WebSocket %s" [accepted]',
            ("1.2.3.4:5555", "/api/v1/game-sessions/7/ws?token=abc"),
        )
        assert RedactTokenFilter().filter(rec) is True
        msg = rec.getMessage()
        assert "abc" not in msg
        assert f"/api/v1/game-sessions/7/ws?token={REDACTED}" in msg

    def test_access_line_with_int_status_is_masked(self):
        rec = _record(
            '%s - "%s %s HTTP/%s" %d',
            ("1.2.3.4:5555", "GET", "/api/v1/notifications/ws?token=abc", "1.1", 101),
            name="uvicorn.access",
        )
        RedactTokenFilter().filter(rec)
        msg = rec.getMessage()
        assert "abc" not in msg
        assert msg.endswith(" 101")

    def test_token_in_preformatted_message_is_masked(self):
        rec = _record("connect /ws?token=abc failed", None)
        RedactTokenFilter().filter(rec)
        assert "abc" not in rec.getMessage()

    def test_dict_args_are_masked(self):
        rec = _record("%(path)s", ({"path": "/ws?token=abc"},))
        RedactTokenFilter().filter(rec)
        assert "abc" not in rec.getMessage()


@pytest.mark.parametrize("logger_name", ["uvicorn.error", "uvicorn.access"])
def test_installed_filter_masks_uvicorn_loggers(logger_name, caplog):
    install_log_redaction()
    logger = logging.getLogger(logger_name)
    with caplog.at_level(logging.INFO, logger=logger_name):
        logger.info('%s - "WebSocket %s" [accepted]', "1.2.3.4:1", "/ws?token=abc")
    assert caplog.records, "nothing was logged"
    assert "abc" not in caplog.text
    assert f"token={REDACTED}" in caplog.text


def test_install_is_idempotent():
    install_log_redaction()
    install_log_redaction()
    logger = logging.getLogger("uvicorn.error")
    assert sum(isinstance(f, RedactTokenFilter) for f in logger.filters) == 1


def test_app_import_installs_redaction():
    import app.main  # noqa: F401

    for name in ("uvicorn.error", "uvicorn.access"):
        assert any(
            isinstance(f, RedactTokenFilter) for f in logging.getLogger(name).filters
        ), name
