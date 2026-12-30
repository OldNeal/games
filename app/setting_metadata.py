"""Local metadata for the bot's game settings."""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1)
    emodzi: str = Field(min_length=1)
    description: str = ""

    @property
    def title(self):
        return f"{self.emodzi} {self.name}"


class Setting(Section):
    group: str
    default_value: bool | int | str
    choices: dict[str, str] = Field(default_factory=dict)
    min_value: int | None = None
    max_value: int | None = None
    zero_label: str = ""

    @model_validator(mode="after")
    def check_range(self):
        if isinstance(self.default_value, str):
            if self.default_value not in self.choices or any(not key or not label for key, label in self.choices.items()):
                raise ValueError(f"{self.name}: invalid choices or default")
            if self.min_value is not None or self.max_value is not None or self.zero_label:
                raise ValueError(f"{self.name}: unexpected numeric options")
        elif self.choices:
            raise ValueError(f"{self.name}: unexpected choices")
        elif isinstance(self.default_value, bool):
            if self.min_value is not None or self.max_value is not None or self.zero_label:
                raise ValueError(f"{self.name}: unexpected numeric options")
        elif (self.min_value is None or self.max_value is None
              or not self.min_value <= self.default_value <= self.max_value):
            raise ValueError(f"{self.name}: invalid bounds or default")
        return self

    def display(self, value):
        if isinstance(value, str):
            return self.choices[value]
        if isinstance(value, bool):
            return "✅ Да" if value else "❌ Нет"
        if value == 0 and self.zero_label:
            return self.zero_label
        return str(value)


class SettingMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    groups: dict[str, Section]
    type_info: dict[str, Section]
    types: dict[str, dict[str, Setting]]

    @model_validator(mode="after")
    def check_references(self):
        if self.types.keys() != self.type_info.keys():
            raise ValueError("types and type_info must contain the same tags")
        for parameters in self.types.values():
            for tag, item in parameters.items():
                if item.group not in self.groups:
                    raise ValueError(f"{tag}: unknown group {item.group}")
        return self


def load_metadata(path: Path):
    with path.open(encoding="utf-8") as source:
        return SettingMetadata.model_validate(json.load(source))


SETTING_METADATA = load_metadata(Path(__file__).parent / "logic" / "setting" / "metadata.json")
