"""Bounded JavaScript dialog handler for ResolveQ sandboxed browser execution.

Prevents silent dismissal of prompt() dialogs from inducing infinite recursion
(e.g. `if (!name) { setUserName(); }` loops), refuses to auto-confirm destructive
confirm() dialogs, records structured audit entries, and GUARANTEES dialogs are
always resolved even if observer logging fails so Chromium never deadlocks.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger("resolveq.browser.dialogs")

DEFAULT_PROMPT_INPUTS = (
    "ResolveQ Test User",
    "resolveq-input-2",
    "resolveq-check",
)

_DESTRUCTIVE_CONFIRM_RE = re.compile(
    r"\b(delete|remove|destroy|drop|erase|purge|wipe|unsubscribe|deactivate|"
    r"terminate|cancel account|close account|reset all|clear all|purchase|buy now|"
    r"place order|checkout|pay now|submit payment|charge card|transfer funds|"
    r"irreversible|cannot be undone|permanently)\b",
    re.IGNORECASE,
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_destructive_dialog(message: str) -> bool:
    return bool(_DESTRUCTIVE_CONFIRM_RE.search(message or ""))


class DialogController:
    def __init__(
        self,
        *,
        on_observe: Callable[[str, str], None] | None = None,
        max_dialogs: int = 5,
        prompt_inputs: tuple[str, ...] = DEFAULT_PROMPT_INPUTS,
        trigger: str = "page_load",
        accept_confirm: bool = True,
    ):
        self.on_observe = on_observe
        self.max_dialogs = max(1, int(max_dialogs))
        self.prompt_inputs = prompt_inputs or DEFAULT_PROMPT_INPUTS
        self.trigger = trigger
        self.accept_confirm = accept_confirm
        self.handled: list[dict[str, Any]] = []
        self.prompt_count = 0
        self.limit_hit = False

    def set_trigger(self, trigger: str) -> None:
        self.trigger = (trigger or "action")[:120]

    def set_next_prompt_inputs(self, inputs: list[str] | tuple[str, ...]) -> None:
        cleaned = tuple(str(x)[:200] for x in inputs if x is not None and str(x).strip())
        if cleaned:
            self.prompt_inputs = cleaned
            self.prompt_count = 0

    def _safe_observe(self, kind: str, message: str) -> None:
        if not self.on_observe:
            return
        try:
            self.on_observe(kind, message)
        except Exception as exc:  # pragma: no cover - defensive guard against observer failure
            logger.warning("Dialog observer failed (%s): %s", kind, exc)

    def _record(
        self,
        *,
        dtype: str,
        message: str,
        action: str,
        supplied_input: str | None,
        attempt: int,
        limit_reached: bool = False,
    ) -> dict[str, Any]:
        entry = {
            "type": dtype,
            "message": message,
            "trigger": self.trigger,
            "action": action,
            "input": supplied_input,
            "attempt": attempt,
            "limit_hit": limit_reached,
            "timestamp": _utc_iso(),
        }
        self.handled.append(entry)
        return entry

    async def handle(self, dialog: Any) -> None:
        dtype = str(getattr(dialog, "type", "alert") or "alert").lower()
        msg = str(getattr(dialog, "message", "") or "")[:240]
        attempt = len(self.handled) + 1

        if attempt > self.max_dialogs:
            self.limit_hit = True
            self._record(
                dtype=dtype,
                message=msg,
                action="dismiss_limit",
                supplied_input=None,
                attempt=attempt,
                limit_reached=True,
            )
            self._safe_observe(
                "automation_dialog_limit",
                f"Dismissed {dtype} dialog after reaching bounded limit ({self.max_dialogs}) during '{self.trigger}': {msg}",
            )
            try:
                await dialog.dismiss()
            except Exception:
                pass
            return

        if dtype == "prompt":
            idx = min(self.prompt_count, len(self.prompt_inputs) - 1)
            val = self.prompt_inputs[idx]
            self.prompt_count += 1
            self._record(
                dtype=dtype,
                message=msg,
                action="accept",
                supplied_input=val,
                attempt=attempt,
            )
            try:
                await dialog.accept(val)
            except Exception:
                pass
            self._safe_observe(
                "dialog_handled",
                f"Accepted JS prompt '{msg}' with test input '{val}' (trigger={self.trigger}, attempt={self.prompt_count})",
            )
        elif dtype == "confirm":
            if not self.accept_confirm or is_destructive_dialog(msg):
                self._record(
                    dtype=dtype,
                    message=msg,
                    action="dismiss_destructive" if is_destructive_dialog(msg) else "dismiss",
                    supplied_input=None,
                    attempt=attempt,
                )
                try:
                    await dialog.dismiss()
                except Exception:
                    pass
                self._safe_observe(
                    "dialog_handled",
                    f"Dismissed JS confirm '{msg}' (safety guard, trigger={self.trigger}, attempt={attempt})",
                )
            else:
                self._record(
                    dtype=dtype,
                    message=msg,
                    action="accept",
                    supplied_input=None,
                    attempt=attempt,
                )
                try:
                    await dialog.accept()
                except Exception:
                    pass
                self._safe_observe(
                    "dialog_handled",
                    f"Accepted non-destructive JS confirm '{msg}' (trigger={self.trigger}, attempt={attempt})",
                )
        elif dtype == "beforeunload":
            self._record(
                dtype=dtype,
                message=msg,
                action="accept",
                supplied_input=None,
                attempt=attempt,
            )
            try:
                await dialog.accept()
            except Exception:
                pass
            self._safe_observe(
                "dialog_handled",
                f"Accepted beforeunload dialog during '{self.trigger}' (attempt={attempt})",
            )
        else:
            # alert
            self._record(
                dtype=dtype,
                message=msg,
                action="accept",
                supplied_input=None,
                attempt=attempt,
            )
            try:
                await dialog.accept()
            except Exception:
                pass
            self._safe_observe(
                "dialog_handled",
                f"Accepted JS {dtype} '{msg}' (trigger={self.trigger}, attempt={attempt})",
            )
