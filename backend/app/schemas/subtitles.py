from pydantic import BaseModel, Field, model_validator


class SubtitleSegment(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    chinese: str = Field(default="", max_length=2000)
    khmer: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def validate_time_range(self):
        if self.end <= self.start:
            raise ValueError("Subtitle end time must be after its start time.")
        return self


class SubtitleUpdate(BaseModel):
    segments: list[SubtitleSegment] = Field(max_length=5000)
