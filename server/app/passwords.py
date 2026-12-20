"""密码策略：长度、字符种类、不能包含账号名。"""

import re

from fastapi import HTTPException

from .config import get_settings

_CLASSES = [(r"[a-z]", "小写字母"), (r"[A-Z]", "大写字母"), (r"[0-9]", "数字"), (r"[^A-Za-z0-9]", "符号")]


def policy_text() -> str:
    s = get_settings()
    text = f"至少 {s.password_min_length} 位"
    if s.password_min_classes > 1:
        text += f"，包含小写字母、大写字母、数字、符号中的至少 {min(s.password_min_classes, 4)} 类"
    return text


def check(password: str, email: str = "") -> None:
    """不符合策略时抛出 400，错误信息直接展示给用户。"""
    s = get_settings()
    if len(password) < s.password_min_length:
        raise HTTPException(400, f"密码太短：{policy_text()}")
    if len(password) > 128:
        raise HTTPException(400, "密码不能超过 128 位")
    classes = sum(1 for pattern, _ in _CLASSES if re.search(pattern, password))
    if classes < min(s.password_min_classes, 4):
        raise HTTPException(400, f"密码太简单：{policy_text()}")
    name = email.split("@")[0].lower()
    if len(name) >= 4 and name in password.lower():
        raise HTTPException(400, "密码不能包含账号名")
