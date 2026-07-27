from importlib import import_module


def get_alias_profile(language: str):
    if language not in {"en", "ja", "ko"}:
        return None
    return import_module(f"{__name__}.{language}")

