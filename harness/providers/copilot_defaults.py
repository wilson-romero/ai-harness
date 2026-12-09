"""What the Copilot provider uses when no measurement (`ui.json`) exists: built-in values for
the timings and the size, and controls found on the page at run time, never by a test prompt.

A person who installs the harness signs in and asks; the probe's measurement is a developer
calibration and, when present, wins over all of this. Without it:

- the page is ready when it shows any visible editable box, and the probe's editor rule (the
  largest one) names the editor on each ready page, before anything is typed;
- a prompt is sent with the button that typing showed or enabled by the editor, else with
  Enter;
- the person's own first question shows which elements are the user turn and the reply
  (`learn_turns`, again on every new conversation; the question is recognised by the first
  characters of what was sent, as a page may collapse a long one), and the address after
  the reply shows where the conversation identifier sits (`learn_reference`). What was learned is kept in `copilot/learned.json` (selectors and
  the shape of the reference, never a value of the page) and used from then on;
- a reply ends only after its text has not changed for DEFAULT_STABILITY_MS: no structural
  signal is known, and a reply cut early is worse than a slow one. A reply that shows its
  action row (two or more controls in it or right after it) ends after a shorter quiet window.

Nothing here is written for one page; the selectors come from the probe's discovery rules.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import ElementHandle, Locator, Page
from playwright.async_api import Error as PlaywrightError

from harness.providers.copilot_ui import (
    MEASUREMENT_DIR,
    ConversationRef,
    EndSignal,
    Locators,
    LocatorSpec,
    UiMeasurement,
    _Strict,
)
from harness.storage.private import private_dir, private_file

LEARNED_FILE = "learned.json"
# A reply's text unchanged this long ends it. The probe's measured windows on the synthetic
# pages are well under a second; a real reply may pause while it searches or thinks, so the
# built-in value is long on purpose: a slower end, never a cut reply.
DEFAULT_STABILITY_MS = 10_000
# The probe measures 2000, 8000, 16000 and 32000. The provider also checks that the editor
# holds every character before sending, so this only refuses earlier and in plain words.
DEFAULT_MAX_PROMPT_CHARS = 8000
# Matches no element: a part not learned yet counts nothing on the page.
UNLEARNED = LocatorSpec(css="ai-harness-unlearned")
# Tried first, before anything is learned: the test ids a known variant of the page marks
# its question text and its reply with (seen on the real page, by structure only, 2026-12-09).
# On a page without them they match nothing and the run-time learning takes over.
KNOWN_QUESTION = LocatorSpec(test_id="chatOutput")
KNOWN_REPLY = LocatorSpec(test_id="markdown-reply")
UNLEARNED_REF = ConversationRef(kind="query_param", param="ai-harness-unlearned")
# Any visible editable box: enough to tell that the chat is ready, before the editor rule runs.
ANY_EDITOR = LocatorSpec(css=", ".join(
    f"{part}:visible" for part in ("textarea", '[contenteditable="true"]',
                                    '[contenteditable="plaintext-only"]', '[role="textbox"]')))


class Learned(_Strict):
    user_turn: LocatorSpec | None = None
    assistant_turn: LocatorSpec | None = None
    conversation_ref: ConversationRef | None = None


def learned_path(data_dir: Path) -> Path:
    return data_dir / MEASUREMENT_DIR / LEARNED_FILE


def load_learned(data_dir: Path) -> Learned:
    """What earlier questions learned; nothing when the file is missing or not valid."""
    try:
        return Learned.model_validate_json(learned_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Learned()


def save_learned(data_dir: Path, learned: Learned) -> None:
    target = learned_path(data_dir)
    private_dir(target.parent)
    private_file(target)
    target.write_text(learned.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")


def default_measurement(learned: Learned) -> UiMeasurement:
    locators = Locators(
        composer=ANY_EDITOR,  # the editor rule names it on each ready page
        send_with="enter",
        user_turn=learned.user_turn or KNOWN_QUESTION,
        assistant_turn=learned.assistant_turn or KNOWN_REPLY,
    )
    return UiMeasurement(
        schema_version=1,
        complete=False,  # built in, not measured
        measured_at="built-in",
        locators=locators,
        conversation_ref=learned.conversation_ref or UNLEARNED_REF,
        end_signal=EndSignal(name="text_stable", window_ms=DEFAULT_STABILITY_MS),
        stability_window_ms=DEFAULT_STABILITY_MS,
        max_prompt_chars=DEFAULT_MAX_PROMPT_CHARS,
    )


async def learn_composer(page: Page) -> LocatorSpec | None:
    """The probe's editor rule on the ready page: of the visible editable boxes outside any
    question, reply or code block and not read-only, the lowest one. Looks only."""
    from harness.probe.copilot_discovery import Discovery, find_editor  # Playwright helpers

    found = Discovery()
    if await find_editor(page, found, lowest=True) is None:
        return None
    return LocatorSpec(**found.locators["composer"])


async def buttons_near(page: Page, composer: Locator) -> dict[int, bool]:
    """The buttons by the editor, and whether each can be clicked now. Looks only."""
    from harness.probe.copilot_discovery import js

    editor = await js(page, "serial", await composer.element_handle())
    if editor is None:
        return {}
    return {b["serial"]: b["visible"] and b["enabled"]
            for b in await js(page, "buttonsNear", editor)}


async def send_button(page: Page, composer: Locator, before: dict[int, bool]) -> LocatorSpec | None:
    """After typing: the first button by the editor that typing made clickable, as a selector
    that matches it alone; None when typing changed none (then Enter sends)."""
    from harness.probe.copilot_discovery import js

    for serial, usable in (await buttons_near(page, composer)).items():
        if usable and not before.get(serial, False):
            selectors = await js(page, "selectors", serial, 1, None)
            if selectors:
                return LocatorSpec(css=selectors[0])
    return None


async def learn_turns(page: Page, prompt: str,
                      editor: ElementHandle | None) -> tuple[LocatorSpec, LocatorSpec] | None:
    """After the person's question went out: selectors for its user turn and its reply, each
    matching exactly that one element now, or None while the page does not show both."""
    from harness.probe.copilot_discovery import js

    pair = await js(page, "turnPair", prompt, editor)
    if not pair:
        return None
    user = await js(page, "selectors", pair["user"], 1, None)
    if not user:
        return None
    reply = await js(page, "selectors", pair["reply"], 1, None)
    if not reply:
        # A reply told apart only by what the question has (`.bubble` against `.bubble.mine`):
        # the selector both match, without the question's.
        both = await js(page, "selectors", pair["reply"], 2, None)
        reply = [f"{selector}:not({user[0]})" for selector in both]
        if not reply or await js(page, "count", reply[0], None) != 1:
            return None
    return LocatorSpec(css=user[0]), LocatorSpec(css=reply[0])


async def is_question(page: Page, prompt: str, element: ElementHandle) -> bool:
    """Whether this turn's text begins with what was sent (squeezed, as the matcher reads)."""
    from harness.probe.copilot_discovery import js

    return bool(await js(page, "startsWithQuestion", prompt, element))


async def question_shown(page: Page, prompt: str) -> bool:
    """Whether the question just sent is on the page, outside navigation (no reply needed)."""
    from harness.probe.copilot_discovery import js

    return bool(await js(page, "findQuestion", prompt))


async def shows_action_row(page: Page, turn: ElementHandle) -> bool:
    """Whether the reply shows the row of controls a page adds when a reply ends."""
    from harness.probe.copilot_discovery import js

    serial = await js(page, "serial", turn)
    return serial is not None and bool(await js(page, "actionRow", serial))


async def text_amount(page: Page) -> int:
    """How many characters of visible text the page shows (a number only)."""
    from harness.probe.copilot_discovery import js

    return int(await js(page, "textAmount"))


DIAGNOSIS_PREFIX_CHARS = 20  # of the squeezed question, searched for in the diagnosis


def squeezed(text: str) -> str:
    """As the page-side matcher compares: no space, line break or invisible character."""
    return "".join(ch for ch in text if not ch.isspace()
                   and ch not in "\u200b\u200c\u200d\u2060\ufeff").lower()


def _path_shape(url: str) -> str:
    """The address's path with every segment that is not a plain word as `<id>`: no host,
    no query, no identifier."""
    segments = [part for part in urlsplit(url).path.split("/") if part]
    return "/" + "/".join(part if part.isalpha() and part.islower() else "<id>"
                          for part in segments)


async def write_diagnosis(page: Page, data_dir: Path, prompt: str, message: str,
                          editor: ElementHandle | None) -> str | None:
    """`copilot/unrecognised-<stamp>.txt`: what the page is made of where the question
    should be, as structure only (see `P.diagnose`): no text of the page, no address but the
    shape of its path, no identifier. Returns the file's name, or None when it could not be
    written. Looks only."""
    from harness.probe.copilot_discovery import js

    needles = [squeezed(prompt)[:DIAGNOSIS_PREFIX_CHARS]]
    person = squeezed(message)[:DIAGNOSIS_PREFIX_CHARS]
    lines = ["# Copilot page: why the question was not recognised (structure only, no text)",
             "", "## page", f"path shape: {_path_shape(page.url)}",
             f"frames: {len(page.frames)}", "", "## matcher"]
    try:
        why = await js(page, "why")
    except PlaywrightError:
        why = None
    lines.append(f"searched: the main frame's document and its open shadow roots; "
                 f"prefix length {(why or {}).get('key', 0)} (squeezed)")
    lines.append(f"result: {json.dumps(why, sort_keys=True)}")
    for index, frame in enumerate(page.frames):
        host = urlsplit(frame.url).hostname or "(none)"
        lines += ["", f"## frame {index}", f"host: {host}"]
        try:
            found = await js(frame, "diagnose", needles + ([person] if person else []),
                             editor if index == 0 else None)
        except PlaywrightError as exc:
            lines.append(f"not readable: {type(exc).__name__}")
            continue
        lines.append(f"editors visible: {found['editors']}; "
                     f"editor shadow depth: {found['editor_shadow_depth']}")
        lines += ["", "### shadow roots", f"open shadow roots: {found['shadow_roots']}"]
        lines += [f"host: {host_}" for host_ in found["shadow_hosts"]]
        titles = ["### sent text (first 20 characters of the question)",
                  "### person's message (first 20 characters of it)"]
        for title, needle in zip(titles, found["needles"]):
            lines += ["", title, f"in innerText: {needle['in_inner_text']}; "
                      f"elements examined: {needle['examined']}; matches: {len(needle['matches'])}"]
            lines += [json.dumps(match, sort_keys=True) for match in needle["matches"]]
        lines += ["", "### message list", json.dumps(found["list"], sort_keys=True)]
    text = "\n".join(lines) + "\n"
    for needle in [*needles, person]:
        if len(needle) >= 8 and needle in squeezed(text):
            return None  # never write anything that holds the question
    name = f"unrecognised-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.txt"
    target = data_dir / MEASUREMENT_DIR / name
    try:
        private_dir(target.parent)
        private_file(target)
        target.write_text(text, encoding="utf-8")
    except OSError:
        return None
    return name


def learn_reference(before: str, after: str) -> ConversationRef | None:
    """Where the identifier sits, from the address before the question and after its reply;
    only a shape that can reopen the conversation (fixed plain words before the identifier)."""
    from harness.probe.copilot_probe import locate_reference

    ref = locate_reference([before], [after])
    if ref is None or ref.url_for("https://host.invalid/", "x") is None:
        return None
    return ref
