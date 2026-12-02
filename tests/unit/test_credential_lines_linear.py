"""Third review of #75, R1: the line detector takes linear time on a hostile line. A line of
1 MiB of each shape (blanks between a name and a word, tabs, both, repeated `: `, a long name,
a long version) goes through `credential_line`, through a capture (`render_capture`) and
through `memory.read`, each well within a generous bound. The Spanish rule's pattern once
ended in `(.*?)\\s*$`, quadratic on a run of blanks; English lines were hit too, since it ran
before the Spanish names were checked.

Fourth round (the patterns of the English rules and of the redactor): each family has its own
1 MiB shapes here. Six were quadratic: the MySQL rule's `.*` after each client name
(`mysql mysql …`: 2.5 s at 48 KB, 1 MiB did not end in 15 minutes), the URL user's scheme from
each `\\b` of a run (`a.a.a.…`), the text form of an OSC escape left open (`<U+001B>]` repeated),
the `.netrc` head from each `\\b` of the machine's name (`machine a.a.…`), the `<…>` value of an
assignment left open (`a=<;` repeated) and the digest name searched before each long run. The
redactor's patterns were already linear; their shapes stay as a guard."""

from __future__ import annotations

import time
from datetime import datetime

import pytest

from harness.text.credential_lines import _drop_escapes, _userinfo, credential_line

SIZE = 1 << 20
BOUND_S = 5.0  # 2 s was tight on a loaded machine (0.73 s seen); a quadratic shape takes minutes
MYSQL_CLIENTS = ("mysql", "mysqldump", "mysqladmin", "mysqlimport", "mysqlshow", "mariadb")

HOSTILE = {
    "spaces": "contraseña: a" + " " * SIZE + "b",
    "tabs": "clave: a" + "\t" * SIZE + "b",
    "mixed": "password: a" + " \t" * (SIZE // 2) + "b",
    "colons": ": " * (SIZE // 2),
    "long-name": "a" * SIZE + ": x",
    "long-version": "clave: 1" + ".1" * (SIZE // 2) + "!",
    "trailing-blanks": "clave: Hunter2024" + " " * SIZE,
    "quote-prefixes": "> " * (SIZE // 2) + "x",
    "bold-blanks": "**clave" + " " * SIZE + "**x",
    # The MySQL rule: each client name, `-p` repeated, a `-p` far away, names mixed.
    **{f"mysql-names-{name}": f"{name} " * (SIZE // (len(name) + 1)) for name in MYSQL_CLIENTS},
    "mysql-dash-p": "mysql -p " * (SIZE // 9),
    "mysql-far-password": "mysql" + " " * SIZE + "-pHunter2024",
    "mysql-far-names": "mysql " * (SIZE // 12) + "x " * (SIZE // 4) + "-pHunter2024",
    "mysql-mixed": " ".join(MYSQL_CLIENTS * (SIZE // 50)) + " -p",
    # A `-p` before every name: each name is looked at, none has a `-p` after it on its line.
    "mysql-names-after-dash-p": "-pabc " + "mysql " * (SIZE // 6),
    # The user of a URL: a run of scheme characters with a word boundary at each step.
    "url-scheme-dots": "a." * (SIZE // 2),
    "url-scheme-dashes": "a-" * (SIZE // 2) + "://x",
    "url-scheme-pluses": "a+" * (SIZE // 2) + ":/",
    "url-users": "a://b " * (SIZE // 6),
    # Colours and links: an OSC left open, raw and in its text form; a CSI left open.
    "osc-text-open": "<U+001B>]" * (SIZE // 9),
    "osc-raw-open": "\x1b]" * (SIZE // 2),
    "csi-open": "\x1b[" + "0" * SIZE,
    # `.netrc`: a machine's name with a word boundary at each step; blanks after the keyword.
    "netrc-machine-dots": "machine " + "a." * (SIZE // 2),
    "netrc-default-blanks": "default password" + " " * SIZE,
    # Assignments: a `<…>` value left open, quotes left open.
    "assignment-open-angles": "a=<;" * (SIZE // 4),
    "assignment-open-quotes": "a=\";" * (SIZE // 4),
    # Long runs after an assignment, none a token: the digest name before each one.
    "long-runs": "x=y " + ("a" * 32 + " ") * (SIZE // 33),
    # The redactor's forms (already linear; a guard).
    "redactor-jwt-heads": "eyJ" + "a" * 10 + ".eyJ" * (SIZE // 4),
    "redactor-pem-headers": "-----BEGIN " + "A " * (SIZE // 2),
    "redactor-key-prefixes": "sk-ant-" + "a" * SIZE,
    "redactor-gitlab-prefixes": "glpat-" * (SIZE // 6),  # each tries 300 characters: the slowest
    # Review of #81, item 1: a line that is not ASCII is looked at again folded (NFKC, marks
    # and format characters dropped, case folded when that makes new letters).
    "fold-dense-marks": "pa" + "\u0301" * SIZE + "ssword: x",
    "fold-full-width": "ｐａｓｓｗｏｒｄ: " + "ｘ" * SIZE,
    "fold-nfd-blanks": "contrasen\u0303a: a" + " " * SIZE + "b",
    "fold-eszett": "paßword: " + "ß" * SIZE,
    "fold-soft-hyphens": "pass" + "\u00ad" * SIZE + "word: x",
    "fold-expanding": "clave: " + "\ufdfa" * (SIZE // 18),  # NFKC makes each one 18 characters
    "fold-marks-on-blanks": "clave: a" + " \u0301" * (SIZE // 2) + "b",
}
# Through the detector only: a capture or a note splits it into its many short lines.
MULTILINE = {
    "mysql-lines": "mysql\n" * (SIZE // 6) + "mysql -pHunter2024",
    # Many `-p` lines, then many name lines: the `-p` are walked past once, not once a line.
    "mysql-dash-p-lines-then-names": "-pabc\n" * (SIZE // 12) + "mysql\n" * (SIZE // 12),
}


@pytest.mark.parametrize("shape", sorted(HOSTILE | MULTILINE))
@pytest.mark.serial
def test_one_mebibyte_line_through_the_detector_is_linear(shape):
    started = time.monotonic()
    credential_line((HOSTILE | MULTILINE)[shape])
    assert time.monotonic() - started < BOUND_S


@pytest.mark.parametrize("shape", sorted(HOSTILE))
@pytest.mark.serial
def test_one_mebibyte_line_in_an_answer_is_captured_in_linear_time(shape):
    from harness.memory import capture

    started = time.monotonic()
    note = capture.render_capture(
        capture.Turn(message="hola", answer=HOSTILE[shape]),
        session_id="0190a000-0000-7000-8000-00000000c0de", project=None,
        machine="equipo-demo", ident="cap-0123456789abcdef", number=1,
        moment=datetime(2026, 12, 1, 17, 5, 12))
    assert time.monotonic() - started < BOUND_S
    assert len(note.data) <= capture.NOTE_MAX_BYTES


@pytest.mark.parametrize("shape", sorted(HOSTILE))
@pytest.mark.serial
def test_a_note_with_such_a_line_is_read_in_linear_time(vault, shape):
    from harness.memory.paths import FILE_MAX_BYTES
    from harness.memory.tools import read_note
    from tests.conftest import write_note

    line = HOSTILE[shape].encode("utf-8")[:FILE_MAX_BYTES - 200].decode("utf-8", "ignore")
    write_note(vault, "Lecciones/linea-larga.md", line)
    started = time.monotonic()
    read_note(vault.resolve(), path="Lecciones/linea-larga.md")
    assert time.monotonic() - started < BOUND_S


@pytest.mark.parametrize("shape", ["mysql-far-password", "mysql-far-names", "mysql-lines"])
def test_a_long_line_with_a_mysql_password_is_still_withheld(shape):
    assert credential_line((HOSTILE | MULTILINE)[shape])


@pytest.mark.parametrize("line", [
    "a." * 1000 + "b://user:" + "pw@host",
    "machine " + "a." * 1000 + " password hunter2",
    "a=<;" * 1000 + " password=hunter2",
    "\x1b]8;;" + "<U+001B>]" * 1000 + "\x07 password=hunter2",
])
def test_a_long_line_with_a_credential_after_a_hostile_run_is_withheld(line):
    assert credential_line(line)


@pytest.mark.parametrize("line", [
    *(f"{name} -u root -pHunter2024" for name in MYSQL_CLIENTS),
    "mysql -u root -pHunter2024 db -h host",
    "mysql -pnope mariadb -u x -pHunter2024",  # the last `-p` after the first name is taken
    "mysql\nmysql -pHunter2024",  # a later name, on the next line, still counts
])
def test_a_password_glued_to_dash_p_after_a_mysql_client_is_withheld(line):
    assert credential_line(line)


@pytest.mark.parametrize("line", [
    "-pHunter2024 mysql",  # the name has to come before the `-p`
    "gcc -pthread main.c",
    "mysql\n-pHunter2024",  # a line break between them: not the same command
    "mysql -pHunter2024 -pxxx",  # the last `-p` is the one taken, and `xxx` is no secret
    "mysqlx -pHunter2024",
    "mysql x-pHunter2024",
    "mysql -p ab",
])
def test_a_dash_p_without_a_client_before_it_is_not_a_mysql_password(line):
    assert not credential_line(line)


@pytest.mark.parametrize(("line", "verdict"), [
    ("machine host.example login me password hunter2", True),
    ("machine a.b.c password x", True),
    ("default login me", True),
    ("machine host\n password x", False),  # `.*` stops at a line break
    ("machine ... password x", False),  # no word boundary in the machine's name
    ("x.y+z://user:" + "pw@host", True),
    ("a://" + "u" * 16 + "@host", True),
    ("_a://" + "u" * 16 + "@host", False),  # no word boundary before the scheme
    ("https://" + "u" * 16 + "@host", True),
    ("https://user@host", False),
    ("see a=<b> and token=abc123", True),
    ("sha256-" + "A1b2C3d4" * 4 + " x=y", False),  # a digest after its name
    ("sha256-\n" + "A1b2C3d4" * 4 + " x=y", False),  # `$` before a final line break
    ("sha-" + "A1b2C3d4" * 4 + " x=y", True),
    ("\x1b]8;;https://x\x07link\x1b]8;;\x07 PGPASSWORD=hunter2", True),
    ("<U+001B>]8;;x<U+001B>\\PGPASSWORD=hunter2", True),  # the text form of `ESC \\` ends it
    ("PGPASSWORD\x1b]8;;x y\x07=hunter2", True),  # the whole link goes, its text with it
    ("PGPASSWORD<U+001B>]8;;x y<U+001B>\\=hunter2", True),
    ("PGPASSWORD<U+001B>]8;;x y<U+0007>=hunter2", True),
    ("token=<your token>", False),  # a placeholder in `<…>`, blanks and all
    ("machine password x", False),  # the keyword is looked for after the machine's name
    ("machine a.password hunter2", True),  # the name ends at its first word boundary
    ("mysql -u root -pHunter2024 -pxy", True),  # `-pxy` is too short to be a `-p` value
    ("PGPASSWORD\x1b]8;;x\x1b\\=hunter2", True),  # the raw `ESC \\` ends a link too
    ("PGPASSWORD\x1b]8;;x<U+0007>y<U+001B>\\=hunter2", False),  # the first end is taken
])
def test_the_verdicts_of_the_rewritten_rules(line, verdict):
    assert credential_line(line) is verdict


@pytest.mark.parametrize(("line", "kept"), [
    ("<U+0007>[31m", "[31m"),  # a text-form BEL is a BEL alone, never a CSI's start
    ("<U+001B>[31mx", "x"),
    ("a\x1b]8;;b<U+0007>c", "ac"),
])
def test_what_is_left_once_the_escapes_are_dropped(line, kept):
    assert _drop_escapes(line) == kept


@pytest.mark.parametrize(("line", "found"), [
    ('a://b"://A@', []),  # the scheme starts at `a`, whose `://` has no user: nothing after it
    ("x a://b" + ":c@h y://" + "u" * 16 + "@h", [("b", ":c"), ("u" * 16, None)]),
])
def test_the_users_found_in_urls(line, found):
    assert list(_userinfo(line)) == found


@pytest.mark.serial
def test_the_mysql_rule_grows_linearly_with_the_line():
    """Quadratic but under 5 s at 1 MiB: a name search restarted from each name (0.26 s at
    256 KiB, 3.0 s at 1 MiB) is only caught by how the time grows. Best of five, the two sizes
    interleaved so a change of load hits both: 4.0 when linear (3.6 to 4.8 with 16 copies
    running at once on 10 cores), 12 to 14 for the quadratic search."""
    small, large = (HOSTILE["mysql-names-after-dash-p"][:size] for size in (SIZE // 4, SIZE))
    times: dict[str, list[float]] = {"small": [], "large": []}
    for _ in range(5):
        for name, line in (("small", small), ("large", large)):
            started = time.perf_counter()
            credential_line(line)
            times[name].append(time.perf_counter() - started)
    assert min(times["large"]) / min(times["small"]) < 8


def test_the_verdicts_on_short_forms_of_those_shapes():
    """The same shapes, short: what the rule says of them does not change with the fix."""
    assert not credential_line("contraseña: a     b")  # more words: prose
    assert credential_line("clave: Hunter2024     ")  # trailing blanks are not words
    assert not credential_line(": : : : ")


@pytest.mark.parametrize("value", ["1.1.1", "4.0.2.1b", "v10.0.0rc1", "1.2.x", "1.2.3_x", "1.2.3-beta",
                                   "2.0+build.7"])
def test_a_version_after_a_spanish_key_name_is_still_not_withheld(value):
    """The version pattern was rewritten to be linear; it accepts the same strings as before."""
    assert not credential_line(f"clave: {value}")
    assert not credential_line(f"**Clave:** {value}")
