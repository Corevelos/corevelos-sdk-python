"""The E2B compatibility facade — the migration door.

This module speaks E2B's *call shapes* over the Corevelos engine: a customer
with an existing ``@e2b/code-interpreter`` (or ``e2b``) integration changes one
import line and their code runs against this platform. It is translation,
nothing more — every method forwards to the Corevelos core (``..``), which owns
the transport, auth, and billing attribution.

What this is deliberately NOT: wire-level impersonation. Pointing the real
``e2b`` package at a Corevelos URL does not work and is not a goal — E2B's wire
talks directly to ``envd`` inside the sandbox, bypassing exactly the
control-plane layer this platform sells. That refusal is recorded as a decision
(Option D) in the platform's TODO.md.

Facade rules (from the Option D decision record):
- E2B's names and module shapes where E2B has the concept.
- E2B's quirks are absorbed HERE (``beta_pause`` is E2B's name; our pause is
  first-class) so their breaking changes never cascade into the core.
- Corevelos-only surfaces (billing, per-key usage) are not disguised as E2B
  anything — reach them from the core entry, ``corevelos``.
- E2B's error classes are NOT emulated: errors stay the core's typed
  ``CorevelosApiError``, branchable on ``error.code`` — faking another vendor's
  error taxonomy would be fabricating behavior.
- E2B surfaces with no platform behind them (``get_host``'s hostname routing,
  secrets manager, git, IAM tokens, filesystem watch, MCP) are not present
  here at all — the "never fabricate" rule.
"""
from .sandbox import Sandbox
from .wait_for import wait_for_timeout

# E2B's ``CodeInterpreter`` — their code-interpreter entry class. In E2B it *is*
# ``Sandbox`` plus a notebook facade; here it is the facade ``Sandbox``, whose
# core already carries ``run_code`` (stateful kernel, results, logs,
# error-as-result).
CodeInterpreter = Sandbox

__all__ = ["Sandbox", "CodeInterpreter", "wait_for_timeout"]
