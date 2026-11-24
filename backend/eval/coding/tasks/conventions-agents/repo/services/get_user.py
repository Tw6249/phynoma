import store
from errors import AppError, ErrorCode


def get_user(user_id: int) -> dict:
    """按 id 获取用户（不返回密码哈希）。"""
    user = store.get_by_id(user_id)
    if user is None:
        raise AppError(ErrorCode.NOT_FOUND, f"用户 {user_id} 不存在")
    return {"id": user["id"], "email": user["email"]}
