"""The data pipeline behind `fsm run`: every fetch/generate step, in order, one at a time.

- `steps`: the steps (`STEPS`), what each reads and writes, and their options.
- `plan`: choosing steps for a run and building each one's command line.
- `runner`: running a plan serially (`run_plan`), with privacy clean-up and failure handling.
- `state`: `.fsm-pipeline-state.json`, which `--since auto` and `fsm status` read.
- `report`: the terminal output.
"""

from .plan import PlanError, PlannedStep, missing_inputs, plan_run, select_steps, step_overrides
from .runner import RunResult, StepResult, run_plan
from .state import State
from .steps import GROUPS, STEPS, STEPS_BY_NAME, RunContext, Step

__all__ = [
    "GROUPS",
    "STEPS",
    "STEPS_BY_NAME",
    "PlanError",
    "PlannedStep",
    "RunContext",
    "RunResult",
    "State",
    "Step",
    "StepResult",
    "missing_inputs",
    "plan_run",
    "run_plan",
    "select_steps",
    "step_overrides",
]
