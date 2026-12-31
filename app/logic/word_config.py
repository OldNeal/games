from app.setting_metadata import SETTING_METADATA


class WordConfig:
    def __init__(self, game):
        self.TYPE_INFO = SETTING_METADATA.type_info[game]
        self.SETTINGS = SETTING_METADATA.types[game]
        self.GROUPS = {
            tag: (group.title, {key: item for key, item in self.SETTINGS.items() if item.group == tag})
            for tag, group in SETTING_METADATA.groups.items()
            if any(item.group == tag for item in self.SETTINGS.values())
        }
        self.DEFAULTS = {key: item.default_value for key, item in self.SETTINGS.items()}

    def new_party_config(self, inherited):
        return {key: inherited.get(key, default) for key, default in self.DEFAULTS.items()}

    def config(self, state):
        return state.get("config", self.DEFAULTS)

    def updated(self, current, patch):
        if not isinstance(patch, dict):
            raise ValueError("Ожидается JSON-объект с настройками.")
        values = self.DEFAULTS | current | patch
        for key, value in values.items():
            item = self.SETTINGS.get(key)
            if not item:
                raise ValueError(f"Неизвестная настройка «{key}».")
            if type(value) is not type(item.default_value):
                raise ValueError(f"Проверьте тип значения «{item.name}».")
            if type(value) is int and not item.min_value <= value <= item.max_value:
                raise ValueError(f"«{item.name}» — от {item.min_value} до {item.max_value}.")
            if item.choices and value not in item.choices:
                raise ValueError(f"«{item.name}» — выберите значение из списка.")
        return values


CONFIGS = {game: WordConfig(game) for game in ("crocodile", "whoami")}
