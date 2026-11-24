"""密码哈希。"""
import hashlib


def hash_password(password: str) -> str:
    return hashlib.sha256(("studio-salt:" + password).encode("utf-8")).hexdigest()


def verify_password(password: str, password_hash: str) -> bool:
    return hash_password(password) == password_hash
