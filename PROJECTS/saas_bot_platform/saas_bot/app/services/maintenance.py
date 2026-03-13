"""Maintenance mode — global flag to block non-admin users."""

maintenance_mode: bool = False


def enable() -> None:
    global maintenance_mode
    maintenance_mode = True


def disable() -> None:
    global maintenance_mode
    maintenance_mode = False


def toggle() -> bool:
    """Toggle and return new state."""
    global maintenance_mode
    maintenance_mode = not maintenance_mode
    return maintenance_mode


def is_active() -> bool:
    return maintenance_mode
