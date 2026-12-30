from app.role_metadata import ROLES
from app.setting_metadata import SETTING_METADATA

TYPE_INFO = SETTING_METADATA.type_info["mafia"]
SETTINGS = SETTING_METADATA.types["mafia"].copy()
for role in ROLES.values():
    if role.threshold_setting:
        key = role.threshold_setting
        SETTINGS[key] = SETTINGS[key].model_copy(update={"name": role.name, "emodzi": role.emodzi})
GROUPS = {
    tag: (group.title, {key: item for key, item in SETTINGS.items() if item.group == tag})
    for tag, group in SETTING_METADATA.groups.items()
    if any(item.group == tag for item in SETTINGS.values())
}
DEFAULTS = {key: item.default_value for key, item in SETTINGS.items()}


def new_party_config(inherited):
    # Only the new lobby uses the current catalog. Historical snapshots stay intact.
    values = {key: inherited.get(key, default) for key, default in DEFAULTS.items()}
    if "guard_from" in inherited:
        values["lover_from"] = DEFAULTS["lover_from"]
        values["bum_from"] = DEFAULTS["bum_from"]
    return values


def config(state):
    rules = state.get("config", DEFAULTS)
    if state.get("status") == "lobby" and not DEFAULTS.keys() <= rules.keys():
        return new_party_config(rules)
    return rules


def updated(current, changes):
    if not isinstance(changes, dict):
        raise ValueError("Ожидается JSON-объект с настройками.")
    values = current | changes
    for key, value in values.items():
        item = SETTINGS.get(key)
        if not item:
            raise ValueError(f"Неизвестная настройка «{key}».")
        if type(value) is not type(item.default_value):
            raise ValueError(f"Проверьте тип значения «{item.name}».")
        if type(value) is int and not item.min_value <= value <= item.max_value:
            raise ValueError(f"«{item.name}» — от {item.min_value} до {item.max_value}.")
    if values["min_players"] > values["max_players"]:
        raise ValueError("Минимум игроков превышает максимум.")
    return values
