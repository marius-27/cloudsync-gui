"""An account's selection (D26) as the OneDrive client's rules (D28).

Checked in the source of client v2.5.12 (``src/clientSideFiltering.d``):

* *Only these folders* is the ``sync_list`` file, which excludes everything
  that no rule includes, with one inclusion per folder (``/A``). A rule
  starting with ``/`` and without ``*`` is matched exactly, segment by
  segment and case-sensitively: no pattern, so nothing needs escaping.
* Every exclusion, in both modes, is ``skip_dir = "/A/Old|/B"`` in the
  configuration file: each path is matched whole, from the synchronized
  root (as the regular expression ``^/A/Old$``, ignoring case), and the
  client checks it before ``sync_list``. Exclusions are never written in
  ``sync_list``: there an exact ``!/A/Old`` also excludes ``/A`` itself,
  since its first segment matches (``clientSideFiltering.d``, "exclusion
  parent root path match"), so nothing in ``A`` would be synchronized.

OneDrive does not allow ``|``, ``*``, ``?`` and the like in names, and the
domain refuses selections with them (:func:`selection_problem`), so the
rules can never be read as patterns or split wrongly.
"""

import json
from dataclasses import dataclass

from cloudsync_gui.domain.models import (
    ProviderType,
    SelectionMode,
    SelectiveSync,
    selection_problem,
)

SYNC_LIST_HEADER = (
    "# Written by CloudSync GUI from the folders chosen for this account.\n"
    "# Changes made here will be overwritten.\n"
)


@dataclass(frozen=True, slots=True)
class OneDriveRules:
    sync_list: str | None
    """The ``sync_list`` file's content; None: no such file."""
    skip_dir: tuple[str, ...]
    """``skip_dir`` paths for the configuration file."""

    @property
    def signature(self) -> str:
        """Identifies the rules, to tell when they change."""
        return json.dumps(
            {"sync_list": self.sync_list, "skip_dir": list(self.skip_dir)},
            sort_keys=True,
        )


EVERYTHING = OneDriveRules(None, ())


def onedrive_rules(selection: SelectiveSync) -> OneDriveRules:
    """The client's rules for ``selection``.

    Raises:
        ValueError: A folder name OneDrive does not allow.
    """
    problem = selection_problem(ProviderType.ONEDRIVE, selection)
    if problem is not None:
        raise ValueError(problem)
    skip_dir = tuple(f"/{path}" for path in selection.excluded)
    if selection.mode is SelectionMode.EVERYTHING:
        return OneDriveRules(None, skip_dir)
    lines = [f"/{path}" for path in selection.included]
    return OneDriveRules(SYNC_LIST_HEADER + "\n".join(lines) + "\n", skip_dir)
