"""Explicit, capability-gated native reasoning limit (not a stop guarantee)."""

MIN_FINAL_HEADROOM = 256


def validate_reasoning_budget(budget, total):
    if type(budget) is not int or type(total) is not int:
        raise ValueError('Reasoning budget and total must be integers')
    if budget < 1 or total - budget < MIN_FINAL_HEADROOM:
        raise ValueError('Reasoning budget must leave at least 256 generation tokens')
    return budget


def apply_reasoning_budget(command, budget, capabilities):
    cmd = list(command)
    if budget is None:
        return cmd
    if not capabilities or capabilities.status != 'ok' or not capabilities.reasoning_budget or not capabilities.offline:
        raise RuntimeError('Reasoning budget unavailable on authorized native runtime')
    total = int(cmd[cmd.index('-n') + 1])
    validate_reasoning_budget(budget, total)
    if '--reasoning-budget' in cmd:
        raise ValueError('Duplicate reasoning budget')
    return cmd + ['--reasoning-budget', str(budget)]
