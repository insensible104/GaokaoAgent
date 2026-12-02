"""Typed failures raised inside the Harness Tool Runtime."""

from __future__ import annotations


class ToolRuntimeError(Exception):
    """Base error with a stable machine-readable error class."""

    error_class = "tool_runtime_error"

    def __init__(self, message: str, *, error_class: str | None = None) -> None:
        super().__init__(message)
        if error_class is not None:
            self.error_class = error_class


class ToolNotFoundError(ToolRuntimeError):
    """Raised when an exact versioned tool reference is not registered."""

    error_class = "tool_not_found"


class ToolRegistrationError(ToolRuntimeError):
    """Raised when a registry entry is invalid or duplicated."""

    error_class = "tool_registration_error"


class InputSchemaError(ToolRuntimeError):
    """Raised when ToolCall arguments fail the declared input schema."""

    error_class = "input_schema_error"


class OutputSchemaError(ToolRuntimeError):
    """Raised when a handler result fails the declared output schema."""

    error_class = "output_schema_error"


class PermissionDeniedError(ToolRuntimeError):
    """Raised when explicit policy or context scope does not allow a call."""

    error_class = "permission_denied"


class HookExecutionError(ToolRuntimeError):
    """Raised when a pre/post hook fails and the failure is observable."""

    error_class = "hook_error"


class ToolTimeoutError(ToolRuntimeError):
    """Raised when a tool exceeds its declared timeout."""

    error_class = "timeout"


class BudgetExceededError(ToolRuntimeError):
    """Raised before execution when the Run budget is exhausted."""

    error_class = "budget_exceeded"


class DuplicateCallError(ToolRuntimeError):
    """Raised when one call id is reused with different arguments."""

    error_class = "duplicate_call"


class IdempotencyConflictError(ToolRuntimeError):
    """Raised when one idempotency key is reused for different work."""

    error_class = "idempotency_conflict"


class InvalidToolOutputError(ToolRuntimeError):
    """Raised when a handler returns something other than a mapping."""

    error_class = "invalid_tool_output"


class ToolExecutionError(ToolRuntimeError):
    """Raised when a handler fails after the call passed all gates."""

    error_class = "execution_error"


__all__ = [
    "BudgetExceededError",
    "DuplicateCallError",
    "HookExecutionError",
    "IdempotencyConflictError",
    "InputSchemaError",
    "InvalidToolOutputError",
    "PermissionDeniedError",
    "OutputSchemaError",
    "ToolExecutionError",
    "ToolNotFoundError",
    "ToolRegistrationError",
    "ToolRuntimeError",
    "ToolTimeoutError",
]
