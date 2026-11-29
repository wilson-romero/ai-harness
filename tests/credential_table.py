"""The table of output lines the credential scan of a run's output must catch and must let
through (third independent review of #63, MEDIA-1 and MEDIA-2). Every value is synthetic, and
each credential-shaped line is put together at import so that this file holds none whole."""

from __future__ import annotations


def _join(*parts: str) -> str:
    return "".join(parts)


V = "hunter2-" + "sintetico"
HEX48 = "0a1b2c3d4e5f6071" "8293a4b5c6d7e8f9" "0a1b2c3d4e5f6071"
B64 = "QWxhZGRpbjpvcGVuIHNlc2FtZQ" "x9Zk3TqWvB7nLp2Rs8"

# (why, line): each must be withheld.
MUST_CATCH = [
    ("PGPASSWORD (no `_` to split at)", _join("PGPASSWORD", "=", V)),
    ("MYSQL_PWD", _join("MYSQL_PWD", "=", V)),
    ("ADMIN_PW", _join("ADMIN_PW", "=", V)),
    ("a bare KEY", _join("KEY", "=", "k3y-", "sintetico")),
    ("a PIN of four digits", _join("PIN", "=", "4821")),
    ("a DSN with a key as its user", _join("SENTRY_DSN=https://", HEX48[:32],
                                           "@o0.ingest.example.test/1")),
    ("a .netrc line", _join("machine api.example.test login demo password ", V)),
    ("a .netrc password line", _join("password ", V)),
    ("a lone hex token", HEX48),
    ("JSON", _join('"password"', ": ", '"', V, '"')),
    ("YAML", _join("password", ": ", "hunter2")),
    ("YAML, quoted", _join("api_key", ": ", "'", V, "'")),
    ("an Authorization header", _join("Authorization: ", "Bearer ", "abcdef0123456789xyz")),
    ("a URL with a token as its user", _join("fetch https://", HEX48[:32], "@o0.example.test/1")),
    ("a URL with a user and password", _join("postgres://app:", "hunter2", "@db.example.test/a")),
    ("an env line with export", _join("export API_TOKEN", "=", "tok_0123", "sintetico")),
    ("an AWS secret key", _join("AWS_SECRET_ACCESS_KEY", "=", B64[:40])),
    ("a camelCase key in JSON", _join('"apiKey"', ": ", '"', V, '"')),
    ("an option with a value", _join("--password", "=", V)),
    ("a long token on an assigned line", _join("session", "=", B64)),
]

# (why, line): each must go back as it is.
MUST_PASS = [
    ("a pytest node id", "tests/test_auth.py::test_password_reset PASSED"),
    ("a pytest failure", "FAILED tests/test_auth.py::test_token_refresh - assert 401 == 200"),
    ("a linter's place", "app/auth.py:3:1: F401 'os' imported but unused"),
    ("an assertion", "E       assert token == expected"),
    ("a diff line with a small number", "+TOKEN_EXPIRED = 3"),
    ("a help text", "  --password=PASSWORD   the password to use"),
    ("a help text's constant", "  --api-key=API_KEY      the key to send"),
    ("an env limit", "MAX_TOKENS=3"),
    ("a yarn lock digest", "  integrity sha512-" + B64 + B64),
    ("a package-lock digest", '"integrity": "sha512-' + B64 + B64 + '",'),
    ("a git object id", "910a87597dd0de73928a38e0647fd238f3657b41"),
    ("a commit line", "commit 910a87597dd0de73928a38e0647fd238f3657b41"),
    ("a test summary", "1 passed in 0.01s"),
    ("code reading a password", "password = getpass.getpass()"),
    ("code copying a token", "token = self.token"),
    ("prose", "Basic authentication required for this endpoint"),
    ("a dictionary key", "key: app.name"),
    ("a sort key", "sort_key = 3"),
    ("plain URLs", "see https://example.test/docs and " + "git@" + "example.test:org/r.git"),
    ("an ssh URL with a short user", "ssh://git@" + "example.test/repo"),
    ("a token count", "tokens: 1234 prompt, 56 completion"),
    ("an empty value", "PASSWORD="),
    ("a placeholder", "API_TOKEN=<your token here>"),
    ("a masked value", "password: ***"),
]
