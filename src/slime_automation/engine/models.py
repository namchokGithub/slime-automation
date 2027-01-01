"""Strict, serializable workflow definitions."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_serializer,
    model_validator,
)

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
Seconds = Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]
# A whole run can be long: games can need many minutes for each round.
MAX_RUN_SECONDS = 24 * 3600
RunSeconds = Annotated[float, Field(gt=0, le=MAX_RUN_SECONDS, allow_inf_nan=False)]
Coordinate = Annotated[int, Field(ge=0, le=100000)]
Pixels = Annotated[int, Field(ge=1, le=100000)]


# How long a new condition or retry waits for its image.
CONDITION_WAIT = 5.0

# Android key names that a step can press, with the text to show for each one.
KEYS = {
    "BACK": "Back",
    "ENTER": "Enter",
    "SPACE": "Space",
    "TAB": "Tab",
    "DPAD_UP": "Up arrow",
    "DPAD_DOWN": "Down arrow",
    "DPAD_LEFT": "Left arrow",
    "DPAD_RIGHT": "Right arrow",
    **{key: key for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
}


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: Identifier
    name: str = Field(default="", max_length=120)
    enabled: bool = Field(default=True, description="Whether a run does this step.")

    @model_serializer(mode="wrap")
    def omit_default_enabled(self, handler) -> dict:
        # Older app versions refuse unknown fields, so write it only when needed.
        data = handler(self)
        if data.get("enabled") is True:
            del data["enabled"]
        return data

    @model_validator(mode="after")
    def validate_roi(self):
        roi = getattr(self, "roi", None)
        if roi is not None and (roi[2] < 1 or roi[3] < 1):
            raise ValueError("ROI width and height must be positive.")
        return self


class Guarded(Step):
    expected_state: Identifier
    expected_next: Identifier | None = None
    timeout: Seconds = 30


class GuardedTap(Guarded):
    wait_limit: float = Field(
        default=0,
        ge=0,
        le=3600,
        allow_inf_nan=False,
        description=(
            "Seconds to wait for the required screen and the target before the tap; "
            "0 checks the screen once."
        ),
    )

    @model_serializer(mode="wrap")
    def omit_default_enabled(self, handler) -> dict:
        data = super().omit_default_enabled(handler)
        if data.get("wait_limit") == 0:
            del data["wait_limit"]
        return data


class Tap(GuardedTap):
    action: Literal["tap"]
    x: Coordinate
    y: Coordinate


class TapTemplate(GuardedTap):
    action: Literal["tap_template"]
    template: Identifier
    roi: list[Coordinate] | None = Field(default=None, min_length=4, max_length=4)
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)


class Swipe(Guarded):
    action: Literal["swipe"]
    x1: Coordinate
    y1: Coordinate
    x2: Coordinate
    y2: Coordinate
    duration_ms: int = Field(gt=0, le=60000)


class TapCenter(Step):
    """Tap the middle of the screen without checking what is on it."""

    action: Literal["tap_center"]


class PressKey(Step):
    """Press an Android key without checking what is on the screen."""

    action: Literal["press_key"]
    key: Literal[*KEYS]


class Wait(Step):
    action: Literal["wait"]
    seconds: Seconds


class WaitFor(Step):
    action: Literal["wait_for"]
    template: Identifier
    roi: list[Coordinate] | None = Field(default=None, min_length=4, max_length=4)
    timeout: Seconds = 30
    retry_limit: int = Field(default=0, ge=0, le=10)
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)


class Detect(Step):
    action: Literal["detect"]
    template: Identifier
    roi: list[Coordinate] | None = Field(default=None, min_length=4, max_length=4)
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)


class Condition(Step):
    action: Literal["condition"]
    template: Identifier
    roi: list[Coordinate] | None = Field(default=None, min_length=4, max_length=4)
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)
    timeout: float = Field(
        default=0,
        ge=0,
        le=3600,
        allow_inf_nan=False,
        description="Seconds to wait for the image; 0 checks the screen once.",
    )
    then: list[WorkflowStep] = Field(default_factory=list, max_length=100)
    otherwise: list[WorkflowStep] = Field(default_factory=list, max_length=100)

    @model_serializer(mode="wrap")
    def omit_default_enabled(self, handler) -> dict:
        data = super().omit_default_enabled(handler)
        if data.get("timeout") == 0:
            del data["timeout"]
        return data


class Loop(Step):
    action: Literal["loop"]
    count: int = Field(ge=1, le=100)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)


class Retry(Step):
    """Run steps again until an image appears, up to `count` times."""

    action: Literal["retry"]
    template: Identifier
    roi: list[Coordinate] | None = Field(default=None, min_length=4, max_length=4)
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)
    timeout: float = Field(
        default=0,
        ge=0,
        le=3600,
        allow_inf_nan=False,
        description=(
            "Seconds to wait for the image after each try; 0 checks the screen once."
        ),
    )
    count: int = Field(ge=1, le=100, description="The most tries.")
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)
    on_failure: Literal["stop", "continue"] = Field(
        default="stop",
        description="What the run does when the image never appears.",
    )


class RunWorkflow(Step):
    action: Literal["run_workflow"]
    workflow: Identifier


class Stop(Step):
    action: Literal["stop"]


WorkflowStep = Annotated[
    Tap
    | TapTemplate
    | Swipe
    | TapCenter
    | PressKey
    | Wait
    | WaitFor
    | Detect
    | Condition
    | Loop
    | Retry
    | RunWorkflow
    | Stop,
    Field(discriminator="action"),
]


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: Identifier
    name: str = Field(min_length=1, max_length=120)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)
    max_steps: int = Field(default=1000, ge=1, le=10000)
    timeout: RunSeconds = 600
    resolution: list[Pixels] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        description="Screen width and height the steps were made for.",
    )

    @model_validator(mode="after")
    def unique_ids(self):
        seen = set()

        def check(steps):
            for step in steps:
                if step.id in seen:
                    raise ValueError(f"Duplicate step id: {step.id}")
                seen.add(step.id)
                if isinstance(step, (Loop, Retry)):
                    check(step.steps)
                elif isinstance(step, Condition):
                    check(step.then)
                    check(step.otherwise)

        check(self.steps)
        return self


Condition.model_rebuild()
Loop.model_rebuild()
Retry.model_rebuild()
Workflow.model_rebuild()
