"""Role catalog shared by the Mafia rules and Telegram interface."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.setting_metadata import SETTING_METADATA, Section


class NightAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    button: str = Field(min_length=1)
    confirmation: str = Field(min_length=1)
    notice: str = Field(min_length=1)
    self_button: str = ""
    self_confirmation: str = ""
    blocked_notice: str = ""
    saved_notice: str = ""


class RuleNote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: str = ""
    disabled: str = ""
    card_enabled: str = ""
    card_disabled: str = ""


class Role(Section):
    faction: Literal["town", "mafia", "independent"]
    card_hint: str = Field(min_length=1)
    threshold_setting: str | None = None
    night: NightAction | None = None
    rule_notes: dict[str, RuleNote] = Field(default_factory=dict)
    used_hint: str = ""

    def describe(self, rules, *, short=False, self_healed=False):
        lines = [self.card_hint if short else self.description]
        for key, note in self.rule_notes.items():
            enabled = rules.get(key, SETTING_METADATA.types["mafia"][key].default_value)
            if short and key == "allow_doctor_self" and self_healed:
                text = self.used_hint
            elif short:
                text = note.card_enabled if enabled else note.card_disabled
            else:
                text = note.enabled if enabled else note.disabled
            if text:
                lines.append(text)
        return ("\n" if short else " ").join(lines)


class RoleMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    factions: dict[str, dict[str, str]]
    deal_order: list[str]
    roles: dict[str, Role]

    @model_validator(mode="after")
    def check_references(self):
        settings = SETTING_METADATA.types["mafia"]
        if set(self.factions) != {"town", "mafia", "independent"}:
            raise ValueError("Invalid Mafia factions")
        if any(not details.get("name") for details in self.factions.values()):
            raise ValueError("A faction name is missing")
        if set(self.roles) != {"civilian", "mafia", "don", "cop", "doctor", "bum",
                               "clown", "kamikaze", "maniac", "lover"}:
            raise ValueError("Role tags must match the implemented Mafia rules")
        optional = set(self.roles) - {"mafia", "civilian"}
        if len(self.deal_order) != len(optional) or set(self.deal_order) != optional:
            raise ValueError("deal_order must list each optional role once")
        for tag, role in self.roles.items():
            if not role.description:
                raise ValueError(f"{tag}: missing description")
            if role.threshold_setting != (f"{tag}_from" if tag in self.deal_order else None):
                raise ValueError(f"{tag}: invalid threshold setting")
            if role.threshold_setting and role.threshold_setting not in settings:
                raise ValueError(f"{tag}: unknown threshold setting")
            if bool(role.night) != (tag not in {"civilian", "clown", "kamikaze"}):
                raise ValueError(f"{tag}: invalid night action")
            for key in role.rule_notes:
                if key not in settings or type(settings[key].default_value) is not bool:
                    raise ValueError(f"{tag}: unknown boolean setting {key}")
        if not {"allow_doctor_self", "allow_repeat_heal"} <= self.roles["doctor"].rule_notes.keys():
            raise ValueError("Missing doctor rule notes")
        if not self.roles["doctor"].used_hint:
            raise ValueError("Missing doctor ability hint")
        if not self.roles["lover"].night.blocked_notice:
            raise ValueError("Missing lover notification")
        doctor = self.roles["doctor"].night
        if not doctor.saved_notice:
            raise ValueError("Missing doctor notification")
        if not (doctor.self_button and doctor.self_confirmation):
            raise ValueError("Missing special action labels")
        return self


def load_metadata(path: Path):
    with path.open(encoding="utf-8") as source:
        return RoleMetadata.model_validate(json.load(source))


ROLE_METADATA = load_metadata(Path(__file__).parent / "logic" / "role" / "metadata.json")
ROLES = ROLE_METADATA.roles
