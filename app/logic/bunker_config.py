from app.setting_metadata import SETTING_METADATA

TYPE_INFO = SETTING_METADATA.type_info["bunker"]
SETTINGS = SETTING_METADATA.types["bunker"]
GROUPS = {
    tag: (group.title, {key: item for key, item in SETTINGS.items() if item.group == tag})
    for tag, group in SETTING_METADATA.groups.items()
    if any(item.group == tag for item in SETTINGS.values())
}
DEFAULTS = {key: item.default_value for key, item in SETTINGS.items()}


def new_party_config(inherited):
    return {key: inherited.get(key, default) for key, default in DEFAULTS.items()}


def config(state):
    rules = state.get("config", DEFAULTS)
    if state.get("status") == "lobby" and not DEFAULTS.keys() <= rules.keys():
        return new_party_config(rules)
    return rules


def enabled_specials(rules):
    actions = [key.removeprefix("special_") for key in GROUPS["specials"][1]
               if rules.get(key, DEFAULTS[key])]
    if not rules["progressive_shelter"] or rules["rounds"] == 1:
        actions = [key for key in actions if key != "scout"]
    if not any(rules[key] for key in GROUPS["categories"][1]):
        actions = [key for key in actions if key not in ("inspect", "swap", "reveal", "peek", "reroll")]
    return actions


def updated(current, changes):
    if not isinstance(changes, dict):
        raise ValueError("Ожидается JSON-объект с настройками.")
    values = DEFAULTS | current | changes
    for key, value in values.items():
        item = SETTINGS.get(key)
        if not item:
            raise ValueError(f"Неизвестная настройка «{key}».")
        if type(value) is not type(item.default_value):
            raise ValueError(f"Проверьте тип значения «{item.name}».")
        if type(value) is int and not item.min_value <= value <= item.max_value:
            raise ValueError(f"«{item.name}» — от {item.min_value} до {item.max_value}.")
        if item.choices and value not in item.choices:
            raise ValueError(f"«{item.name}» — выберите значение из списка.")
    if values["min_players"] > values["max_players"]:
        raise ValueError("Минимум игроков превышает максимум.")
    if sum(values[key] for key in GROUPS["categories"][1]) + 1 < values["rounds"]:
        raise ValueError("Включите больше характеристик или сократите число раундов.")
    if values["specials"] and not enabled_specials(values):
        raise ValueError("Для этих правил нет доступных особых действий. Включите другое действие или отключите их в правилах.")
    return values
