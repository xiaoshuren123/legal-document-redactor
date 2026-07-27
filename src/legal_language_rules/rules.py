# -*- coding: utf-8 -*-
"""法律语言规则分派入口；具体规则由各语言模块提供。"""


def recognize_legal_entities(text: str, language: str):
    if language == "en":
        from .en import recognize
    elif language == "ja":
        from .ja import recognize
    elif language == "ko":
        from .ko import recognize
    else:
        return ()
    return tuple(recognize(text))

