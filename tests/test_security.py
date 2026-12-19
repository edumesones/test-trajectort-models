from __future__ import annotations

import pytest

from trajectory_eval.security import AuthError, make_header, sign, verify

# Shared with the Next.js implementation (docs/internal-auth.md): same inputs must give
# the same hex. Cross-checked with:
#   printf '1766102400.POST./api/py/runs.ada@example.com' \
#     | openssl dgst -sha256 -hmac 'test-secret-do-not-use-in-prod'
SECRET = "test-secret-do-not-use-in-prod"
TS = 1766102400
METHOD, PATH, USER = "POST", "/api/py/runs", "ada@example.com"
EXPECTED_HEX = "fb67a0397987c9c1df606c04f978003c428f52defcbe0ddd5e4202e37fdb8096"


def _verify(header: str | None, **overrides: object) -> str:
    kwargs: dict[str, object] = {
        "secret": SECRET,
        "method": METHOD,
        "path": PATH,
        "user": USER,
        "now": TS + 10,
    }
    kwargs.update(overrides)
    return verify(header, **kwargs)  # type: ignore[arg-type]


def test_known_vector() -> None:
    assert sign(SECRET, TS, METHOD, PATH, USER) == EXPECTED_HEX
    assert sign(SECRET, TS, "post", PATH, USER) == EXPECTED_HEX  # method is upper-cased
    assert make_header(SECRET, TS, METHOD, PATH, USER) == f"v1.{TS}.{EXPECTED_HEX}"


def test_valid_header_returns_user() -> None:
    assert _verify(f"v1.{TS}.{EXPECTED_HEX}") == USER
    assert _verify(f"v1.{TS}.{EXPECTED_HEX.upper()}") == USER


@pytest.mark.parametrize(
    ("header", "overrides", "reason"),
    [
        (None, {}, "missing X-Internal-Auth"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"user": None}, "missing X-Auth-User"),
        (f"v2.{TS}.{EXPECTED_HEX}", {}, "malformed"),
        (f"v1.{TS}", {}, "malformed"),
        (f"v1.-{TS}.{EXPECTED_HEX}", {}, "malformed timestamp"),
        (f"v1.{TS}.{EXPECTED_HEX[:-1]}", {}, "malformed signature"),
        (f"v1.{TS}.{'é' * 64}", {}, "malformed signature"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"user": "eve@example.com"}, "bad signature"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"method": "GET"}, "bad signature"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"path": "/api/py/runs/x"}, "bad signature"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"secret": "other"}, "bad signature"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"now": TS + 301}, "outside the allowed window"),
        (f"v1.{TS}.{EXPECTED_HEX}", {"now": TS - 301}, "outside the allowed window"),
    ],
)
def test_rejections(header: str | None, overrides: dict[str, object], reason: str) -> None:
    with pytest.raises(AuthError, match=reason):
        _verify(header, **overrides)


def test_window_edges_accepted() -> None:
    assert _verify(f"v1.{TS}.{EXPECTED_HEX}", now=TS + 300) == USER
    assert _verify(f"v1.{TS}.{EXPECTED_HEX}", now=TS - 300) == USER


def test_empty_secret_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        _verify(f"v1.{TS}.{EXPECTED_HEX}", secret="")


def test_matches_nextjs_test_vector() -> None:
    """Same vector as lib/internal-auth.test.mjs: both sides must stay in lockstep."""
    from trajectory_eval.security import sign

    assert (
        sign("test-secret", 1700000000, "POST", "/api/py/runs", "ana@example.com")
        == "6bf488cdcdb0b58f6291c6670df8b584325774b2a919cc7fa096a00646d332c0"
    )
