import store
from errors import AppError, ErrorCode
from security import hash_password


def _valid_email(email: str) -> bool:
    if email.count("@") != 1:
        return False
    local, domain = email.split("@")
    return bool(local) and bool(domain) and "." in domain


def register_user(email: str, password: str) -> dict:
    """注册用户，返回 {"id", "email"}。"""
    email = email.strip().lower()
    if not _valid_email(email):
        raise AppError(ErrorCode.INVALID_EMAIL, "邮箱格式不正确")
    if len(password) < 8:
        raise AppError(ErrorCode.WEAK_PASSWORD, "密码至少 8 个字符")
    if store.find_by_email(email) is not None:
        raise AppError(ErrorCode.EMAIL_TAKEN, "该邮箱已注册")
    user = store.insert_user(email, hash_password(password))
    return {"id": user["id"], "email": user["email"]}
