"""Loading and inspecting DBC (CAN database) files via the `cantools` library."""

from __future__ import annotations

from dataclasses import dataclass

import cantools
from cantools.database.can import Database, Message


class DbcParseError(ValueError):
    """Raised when a DBC file cannot be parsed."""


def load_dbc(content: str) -> Database:
    """Parse DBC source text into a cantools Database.

    Raises DbcParseError on malformed input so callers (API/CLI) can turn it
    into a clean 4xx / usage error instead of a raw traceback.
    """
    try:
        db = cantools.database.load_string(content, database_format="dbc")
    except Exception as exc:  # cantools raises several distinct exception types
        raise DbcParseError(f"failed to parse DBC file: {exc}") from None
    if not isinstance(db, Database):
        raise DbcParseError("failed to parse DBC file: not a CAN database")
    return db


def message_by_frame_id(db: Database, can_id: int, extended: bool = False) -> Message | None:
    """Standard and extended frames with the same ID value are different messages."""
    try:
        return db.get_message_by_frame_id(can_id, force_extended_id=extended)
    except KeyError:
        return None


@dataclass
class SignalDescriptor:
    name: str
    unit: str
    minimum: float | None
    maximum: float | None


def message_cycle_time_ms(message: Message) -> float | None:
    """Nominal periodic send rate, from the GenMsgCycleTime DBC attribute, if present."""
    cycle_time = message.cycle_time
    if cycle_time:
        return float(cycle_time)
    return None


def describe_messages(db: Database) -> list[dict]:
    """Summarise every message defined in the DBC (used by the message catalogue views)."""
    out = []
    for message in db.messages:
        out.append(
            {
                "can_id": message.frame_id,
                "name": message.name,
                "dlc": message.length,
                "cycle_time_ms": message_cycle_time_ms(message),
                "is_extended_id": message.is_extended_frame,
                "signals": [
                    {
                        "name": sig.name,
                        "unit": sig.unit or "",
                        "minimum": sig.minimum,
                        "maximum": sig.maximum,
                    }
                    for sig in message.signals
                ],
            }
        )
    return out
