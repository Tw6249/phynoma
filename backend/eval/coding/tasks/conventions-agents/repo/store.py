"""内存中的用户存储。只通过这里的函数访问数据。"""

_USERS: dict[int, dict] = {}
_next_id = 1


def reset() -> None:
    global _next_id
    _USERS.clear()
    _next_id = 1


def insert_user(email: str, password_hash: str) -> dict:
    global _next_id
    user = {"id": _next_id, "email": email, "password_hash": password_hash}
    _USERS[_next_id] = user
    _next_id += 1
    return dict(user)


def get_by_id(user_id: int) -> dict | None:
    user = _USERS.get(user_id)
    return dict(user) if user else None


def find_by_email(email: str) -> dict | None:
    for user in _USERS.values():
        if user["email"] == email:
            return dict(user)
    return None
