from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from .store import stamp

Short = Annotated[str, Field(min_length=1, max_length=160)]
Text = Annotated[str, Field(min_length=1, max_length=8000)]
Time = Annotated[str, AfterValidator(stamp)]
Positive = Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]
Load = Annotated[float, Field(ge=0, le=2000, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Session(Model):
    at: Time
    name: Short = "Gym session"
    zone: Short = "Asia/Kolkata"
    until: Time | None = None

    @model_validator(mode="after")
    def bounds(self):
        from zoneinfo import ZoneInfo

        ZoneInfo(self.zone)
        if self.until and self.until <= self.at:
            raise ValueError("End must follow start")
        return self


class InSession(Model):
    session: Short


class ReportedLoad(Model):
    kg: Load
    convention: Literal["total", "per_dumbbell", "machine", "bodyweight", "assisted", "unspecified"] = "unspecified"


class Exercise(InSession):
    reported_load: ReportedLoad | None = None
    name: Short
    equipment: Short | None = None
    phase: Literal["warm_up", "work", "rest", "cool_down"] = "work"
    order: int = Field(ge=1, le=1000)
    circuit: Short | None = None
    round: int | None = Field(default=None, ge=1, le=100)
    notes: Text | None = None


class SetDetail(Model):
    reps: int | None = Field(default=None, ge=0, le=10000)
    kg: Load | None = None
    convention: Literal["total", "per_dumbbell", "machine", "bodyweight", "assisted", "unspecified"] = (
        "unspecified"
    )
    implements: int | None = Field(default=None, ge=1, le=8)
    hold_s: Positive | None = None
    duration_s: Positive | None = None
    speed_kmh: Positive | None = None
    incline_pct: float | None = Field(default=None, ge=-40, le=50)
    rpe: float | None = Field(default=None, ge=0, le=10)
    rir: int | None = Field(default=None, ge=0, le=30)
    marker: Short | None = None
    at: Time | None = None
    until: Time | None = None
    approx_at: Time | None = None
    notes: Text | None = None

    @model_validator(mode="after")
    def time_bounds(self):
        if self.until and (not self.at or self.until <= self.at):
            raise ValueError("End needs an earlier start")
        return self


class ExerciseSet(SetDetail, InSession):
    exercise: Short
    order: int = Field(ge=1, le=1000)


class Marker(InSession):
    at: Time
    label: Short


class Finish(InSession):
    until: Time
    expected_revision: int = Field(ge=1)


class Narration(InSession):
    text: Text
    at: Time | None = None
    use_ai: bool = False


class Correction(Model):
    id: Short
    expected_revision: int = Field(ge=1)
    changes: SetDetail


class Measurement(Model):
    at: Time
    metric: Literal["weight", "waist", "body_fat"]
    value: Positive
    unit: Literal["kg", "cm", "%"]

    @model_validator(mode="after")
    def units(self):
        if self.unit != {"weight": "kg", "waist": "cm", "body_fat": "%"}[self.metric]:
            raise ValueError("Unit does not match measurement")
        return self


class Observation(Model):
    at: Time
    text: Text


class Goal(Model):
    metric: Short
    target: float
    unit: Short
    due: Time
    id: Short | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class Confirm(InSession):
    set_id: Short
    start: Time
    end: Time
    expected_revision: int = Field(ge=1)
    reason: Short


class Sync(Model):
    pass


class DraftExercise(Model):
    name: Short
    phase: Literal["warm_up", "work", "rest", "cool_down"] = "work"
    sets: list[SetDetail] = Field(min_length=1, max_length=100)


class Draft(Model):
    exercises: list[DraftExercise] = Field(max_length=100)
    questions: list[Short] = Field(default_factory=list, max_length=100)


class WorkoutDay(Model):
    day: date


class ConfirmWorkoutNote(Model):
    note_id: Short
    expected_revision: int = Field(ge=1)
    warmup_id: Short
    cooldown_id: Short


class NoteExercise(DraftExercise):
    reported_load: ReportedLoad | None = None
    notes: Text | None = None
    # A log can name an exercise without reporting any sets.
    sets: list[SetDetail] = Field(default_factory=list, max_length=100)


class NoteDraft(Draft):
    exercises: list[NoteExercise] = Field(max_length=100)


class SaveWorkoutNote(WorkoutDay):
    source: Literal["dot", "grok", "manual"]
    text: Text
    draft: NoteDraft | None = None
    note_id: Short | None = None
    expected_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def editing(self):
        if self.draft is not None:
            for exercise in self.draft.exercises:
                if exercise.reported_load and exercise.sets:
                    raise ValueError("Use per-set loads when the set count is known")
                if any(s.at or s.until or s.approx_at or s.marker for s in exercise.sets):
                    raise ValueError("Review set timing separately from workout notes")
        if (self.note_id is None) != (self.expected_revision is None):
            raise ValueError("Editing a note requires its ID and current revision")
        return self


class WorkoutNote(WorkoutDay):
    source: Literal["dot", "grok", "manual"]
    text: Text
    draft: NoteDraft
    status: Literal["pending", "confirmed"] = "pending"
    session: Short | None = None
    exercise_ids: list[Short] = Field(default_factory=list, max_length=100)
    set_ids: list[Short] = Field(default_factory=list, max_length=10000)


class Bookends(InSession):
    warmup_id: Short
    cooldown_id: Short
    work_start: Time
    work_end: Time
