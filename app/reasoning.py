from typing import Literal

ReasoningEffort = Literal["none", "low", "medium", "high", "max"]


def deepseek_reasoning_options(effort: ReasoningEffort) -> dict | None:
    """Return DeepSeek options, or None when the caller must stay local."""
    if effort == "none":
        return None
    mapped, thinking, temperature = {
        "low": ("low", "disabled", 0.3),
        "medium": ("high", "disabled", 0.3),
        "high": ("high", "enabled", 0.1),
        "max": ("max", "enabled", 0.1),
    }[effort]
    return {
        "reasoning_effort": mapped,
        "thinking": {"type": thinking},
        "temperature": temperature,
    }
