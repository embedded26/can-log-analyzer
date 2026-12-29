# ADR-0002: Nominal (non-bit-stuffed) bus-load model

- Status: Accepted
- Date: 2026-12-01

## Context
Classic CAN frames use bit stuffing (an extra bit inserted after five consecutive
identical bits), which makes the *exact* on-wire bit count data-dependent and only
knowable by simulating the stuffing byte-for-byte. A bit-accurate simulation is
possible but adds complexity and is sensitive to implementation bugs, for a number that
is fundamentally approximate anyway (real buses also have inter-frame gaps and
arbitration losses that vary with traffic).

## Decision
Bus load is computed from a fixed overhead per frame (47 bits for standard 11-bit IDs,
67 bits for extended 29-bit IDs, based on the CAN 2.0 frame format) plus 8 bits per data
byte, with no bit-stuffing simulation. This is documented clearly in
[bus_load.py](../../src/can_analyzer/services/bus_load.py) as a conservative, repeatable
estimate.

## Consequences
- Positive: load percentages are deterministic and easy to reason about and test.
- Positive: no risk of a stuffing-simulation bug silently under/over-counting bits.
- Negative: reported load is typically a few percent lower than what an oscilloscope or
  a bit-accurate analyzer would show, especially on buses with many repeated bit
  patterns. This is acceptable for trend/threshold monitoring (e.g. "is the bus
  approaching saturation") rather than certification-grade measurement.

## Update 2026-12-29: CAN FD
CAN FD frames are counted by the same rule, split into the part sent at the nominal bit rate and
the part sent at the data bit rate. The fixed stuff bits of the CAN FD checksum are counted,
because they do not depend on the data. Each interface of a log has its own load.
