"""Every reason a work-folder tool can refuse with (workspace-tools design D1-D4, B1-5).

Stable strings: they are printed, tested and stored in `workspace_events.code`, whose CHECK
(migration 016, which rebuilds 014's table) lists exactly `EVENT_CODES`, that is `CODES` and
the search's own `SEARCH_CODES` (tests/unit/test_workspace_audit.py compares the two).
"""

from __future__ import annotations

from harness.core.errors import HarnessError

OK = "ok"

# The work folder itself (D1).
ROOT_CODES = (
    "device_path",
    "not_absolute",
    "root_not_found",
    "link",
    "not_a_directory",
    "harness_repo",
    "data_dir",
    "vault",
    "code_run_root",  # in the closed list; checked once code-run exists (design B1-3)
    "home",
    "filesystem_root",
    "mount_point",
    "workspace_changed",
    # windows-parity-5 (migration 014): no home folder named, a folder of the operating system,
    # a folder too large for the search of a second path.
    "home_unknown",
    "system_folder",
    "too_large_to_check",
)
# The shape of a relative path, decided on the string alone (D2, phase 1).
FORM_CODES = (
    "empty_path",
    "path_too_long",
    "absolute",
    "backslash",
    "colon",
    "forbidden_character",
    "invisible_character",
    "not_nfc",
    "empty_component",
    "dot_component",
    "component_too_long",
    "trailing_dot_or_space",
    "reserved_name",
)
# The real path and the open (D2, phases 2 and 3).
WALK_CODES = (
    "not_found",
    "name_not_exact",
    "not_regular",
    "hard_link",
    "changed",
    "outside_root",
    "unreadable",
)
# What is never read even inside the folder (D3).
RULE_CODES = ("denied_component", "denied_name", "credential_in_file", "binary", "too_large")
READ_CODES = ("offset_out_of_range",)
# A call of `/plan` or `/agent` cut before it answered (B2-9): never a refusal, only audited.
CALL_CODES = ("timeout", "interrupted")

CODES = tuple(dict.fromkeys((OK, *ROOT_CODES, *FORM_CODES, *WALK_CODES, *RULE_CODES,
                              *READ_CODES, *CALL_CODES)))
# What only `glob` and `grep` can end with (workspace-search D6). Kept apart from CODES, so that
# WRITE_RESULT_CODES, and with it the CHECK of `workspace_writes` (012), does not change.
SEARCH_CODES = (
    "pattern_invalid",  # the pattern is outside its grammar or does not compile
    "pattern_too_slow",  # the matcher took longer than its time on one file and was killed
    "search_failed",  # the matcher did not start, did not answer or died
)
EVENT_CODES = tuple(dict.fromkeys((*CODES, *SEARCH_CODES)))
# Refusals decided from the arguments alone, before the disk is touched: audited as a denied
# call (`argument_invalid`), not as a failed one.
STRING_CODES = frozenset(FORM_CODES) | {"denied_component", "denied_name", "pattern_invalid"}

# What only a write or an edit can end with (workspace-write D2-D8). Kept apart from CODES:
# `workspace_events` (011) lists exactly CODES; a write's code goes to `workspace_writes` (012),
# whose CHECK lists exactly WRITE_RESULT_CODES (tests/unit/test_workspace_write_audit.py).
WRITE_CODES = (
    "hidden_target",
    "exists",
    "name_collision",
    "parent_missing",
    "no_match",
    "ambiguous_match",
    "no_change",
    "mixed_newlines",
    "read_only",
    "not_read",
    "changed_since_read",
    "changed_since_prepare",
    "invisible_in_content",
    "not_nfc_content",
    "credential_in_content",
    "diff_too_large",
    "target_busy",
    "write_failed",
    "list_changed",
    "uncertain",  # never a refusal: the outcome of a write that cannot be confirmed
    "auto_run_target",  # review of 1adfc1f, finding 7: .pth, sitecustomize, site-packages
)
WRITE_RESULT_CODES = tuple(dict.fromkeys((*CODES, *WRITE_CODES)))

# What only `/undo` can end with (workspace-undo D5). Kept apart again: an undo's code goes to
# `workspace_undos` (015), whose CHECK lists exactly UNDO_RESULT_CODES
# (tests/unit/test_workspace_undo_audit.py); an undo can also end with any write code.
UNDO_CODES = (
    "no_workspace",
    "nothing_to_undo",
    "last_write_uncertain",
    "created_file",
    "pre_image_missing",
    "pre_image_invalid",
    "other_folder",
    "changed_since_apply",
    # Review of #56: the loser of two undos of one write (finding 3), and /undo while a plan
    # or a loop is in course (finding 6).
    "already_undone",
    "workspace_busy",
)
UNDO_RESULT_CODES = tuple(dict.fromkeys((*WRITE_RESULT_CODES, *UNDO_CODES)))
# What a refusal can carry: any write or undo code, and the three of `glob` and `grep`.
REFUSAL_CODES = frozenset(UNDO_RESULT_CODES) | frozenset(SEARCH_CODES)


class WorkspaceRefused(HarnessError):
    """A controlled refusal. `detail` is written by the harness and never holds file text."""

    def __init__(self, code: str, detail: str = "") -> None:
        assert code in REFUSAL_CODES and code not in (OK, "uncertain"), code
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail
