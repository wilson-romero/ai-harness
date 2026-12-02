"""The table of output lines the credential scan of a run's output must catch and must let
through (third independent review of #63, MEDIA-1 and MEDIA-2). Every value is synthetic, and
each credential-shaped line is put together at import so that this file holds none whole."""

from __future__ import annotations


def _join(*parts: str) -> str:
    return "".join(parts)


V = "hunter2-" + "sintetico"
E = "<U+001B>"  # an escape as a line of output shows it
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
    # Review of #65, ALTA-1: colour escapes, raw and as the output shows them.
    ("grep --color, as shown", _join(E, "[35m./.env", E, "[m", E, "[36m:", E, "[m", E,
                                     "[32m1", E, "[m", E, "[36m:", E, "[m", E, "[01;31m", E,
                                     "[KPGPASSWORD", E, "[m", E, "[K=", V)),
    ("an escape, raw", _join("\x1b[32mPASSWORD=", V, "\x1b[0m")),
    ("pytest --color, as shown", _join(E, "[31mE       DB_PASSWORD=", V, E, "[0m")),
    ("an OSC link around it", _join(E, "]8;;file:///srv/x", "<U+0007>", "PGPASSWORD=", V, E,
                                    "]8;;", "<U+0007>")),
    # MEDIA-2: the token after the scheme is what counts.
    ("Bearer, letters only", _join("Authorization: ", "Bearer ", "abcdefghijklmnop", "qrstuvwx")),
    ("bearer, in small letters", _join("authorization: ", "bearer ", "abcdefsynthetic", "token")),
    ("Basic", _join("Authorization: ", "Basic ", "dXNlcjpw", "YXNz")),
    # MEDIA-3: the frequent shapes.
    ("Set-Cookie", _join("Set-Cookie: ", "session=abc123", "sintetico; Path=/; HttpOnly")),
    ("curl -v cookie", _join("< set-cookie: ", "sid=Zx9", "sintetico; Secure")),
    ("an option and its value", _join("--password ", V)),
    ("mysql -p", _join("mysql -u app ", "-p", "hunter2sintetico", " app")),
    ("YAML, letters only", _join("password", ": ", "correcthorse")),
    ("code, letters only", _join("DB_PASSWORD", " = ", "correcthorse")),
    ("DBPASS", _join("DBPASS", "=", V)),
    ("PGPASS", _join("PGPASS", "=", V)),
    ("CREDS", _join("CREDS", "=", V)),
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
    # Kept passing after the review of #65.
    ("a coloured pytest report", E + "[32mtests/test_auth.py::test_password_reset PASSED" + E
     + "[0m"),
    ("a wrong password message", "Password: incorrect"),
    ("a compiler flag", "gcc -pthread -o app main.c"),
    ("a help line for -p", "  -p, --port PORT   the port to listen on"),
    ("a cookie placeholder", "Set-Cookie: <name>=<value>"),
    ("a test count", "TESTS_PASSED=3"),
    ("a bypass flag", "bypass_cache = True"),
    ("an option naming a token's file", "gh auth login --token-file ./tok.txt"),
    ("a password from stdin", "docker login --password-stdin --username demo"),
    ("a help line with a placeholder", "  --password PASSWORD   the password to use"),
    ("a short cookie", "Cookie: theme=dark"),
    ("a cookie's attributes", "Set-Cookie: lang=en; Max-Age=86400; Path=/"),
    ("a bypass list", "  bypass_list: proxy-1.example.test"),
    ("an Authorization placeholder", "Authorization: Bearer <token>"),
    ("an Authorization from a variable", "Authorization: Bearer $TOKEN"),
    ("a coloured help text", E + "[1m--password" + E + "[0m=PASSWORD"),
]
