# ADR-0003: Generic rolling-counter + checksum scheme

- Status: Accepted
- Date: 2026-12-01

## Context
Many real vehicle and machine CAN networks protect safety- or integrity-relevant
messages with a rolling counter (to detect dropped/duplicated/replayed frames) and a
checksum (to detect bit corruption), but the exact algorithms are manufacturer-specific
and often confidential. This project needs a demonstrable, testable scheme without
reproducing any real OEM's proprietary algorithm.

## Decision
Define a simple, original scheme for this project: any DBC message that defines a
signal literally named `Counter` (4 bits, 0-15) and a signal named `Checksum` (a full
byte) is checked as follows:

- the counter must increment by exactly 1, wrapping at 16, between consecutive frames
  of that message;
- the checksum byte must equal `0xFF XOR (XOR of every other byte in the payload)`.

Both the sample DBC (`scripts/sample_vehicle.dbc`, message `SAFETY_STATUS`) and the
synthetic log generator implement this exact scheme, and `fault_detection.py` validates
against it.

## Consequences
- Positive: fully original, generic, and safe to publish; clearly documented as a
  project-specific scheme rather than a reverse-engineered real-world one.
- Positive: easy to extend to additional messages by naming their signals `Counter` and
  `Checksum` in the DBC - no per-message configuration needed.
- Negative: does not model more elaborate real-world schemes (e.g. counters spanning
  multiple messages, or CRC-based checksums); documented as a known limitation.
