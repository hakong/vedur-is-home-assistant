"""Run archived raw JSON through the actual pilot parser and freshness model."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from custom_components.vedur_is.temperature import (
    InvalidResponse,
    TemperatureState,
    parse_temperature,
)

from .replay_temperature_policy import replay


class PilotReplay:
    def __init__(self):
        self.state = TemperatureState()

    def receive(self, now, *, problem):
        self.state.fail(problem)
        return self.result(now)

    def result(self, now):
        # The archived timeline is monotonic; clock jumps are synthetic tests.
        return SimpleNamespace(
            status=self.state.status(now, now), latest_result=self.state.latest_result
        )


def deliver(policy, payload, station, now):
    try:
        reading = parse_temperature(payload, station)
    except InvalidResponse as err:
        return policy.receive(now, problem=str(err))
    policy.state.accept(reading, now, now)
    return policy.result(now)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(
        args.snapshot, args.archive, policy_factory=PilotReplay, deliver_reading=deliver
    )
    result["method"] = (
        "Actual pilot JSON parser and temperature model, replayed at archived receipt times. "
        "No HA runtime or rescheduled polling. Two-minute timestamp-skew tolerance; "
        "20/30-minute age limits. Comparison stations are not approved for these limits."
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
