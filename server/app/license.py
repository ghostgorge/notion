"""授权许可（私有化部署的商业授权）。

许可是一段签名文本：`WM1.<base64url(JSON)>.<base64url(Ed25519 签名)>`，内容包括客户名称、版本、
座席数（可启用账号数）、到期时间等。产品内置厂商公钥离线验签，不需要连接任何外部服务。

厂商侧签发：
    python -m app.license keygen  --out vendor            # 生成 vendor.key（私钥，妥善保管）与 vendor.pub
    python -m app.license issue   --key vendor.key --customer "某某集团" --seats 500 --days 365 > customer.lic
发布前把 vendor.pub 的内容写入 LICENSE_PUBLIC_KEY 环境变量，或替换下方 BUILTIN_PUBLIC_KEY。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .config import get_settings

PREFIX = "WM1"
# 内置验签公钥：正式发行时替换为厂商自己的公钥（私钥绝不能放进代码仓库）
BUILTIN_PUBLIC_KEY = ""

EDITIONS = {"standard": "标准版", "enterprise": "企业版", "trial": "试用版"}


@dataclass
class License:
    customer: str
    edition: str = "enterprise"
    seats: int = 0
    issued_at: str = ""
    expires_at: str | None = None  # ISO 日期；为空表示永久
    license_id: str = ""
    features: list[str] = field(default_factory=list)

    @property
    def expired(self) -> bool:
        return bool(self.expires_at) and datetime.fromisoformat(self.expires_at).replace(tzinfo=UTC) < datetime.now(UTC)


class LicenseError(ValueError):
    pass


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def public_key() -> Ed25519PublicKey | None:
    pem = get_settings().license_public_key.strip() or BUILTIN_PUBLIC_KEY.strip()
    if not pem:
        return None
    key = serialization.load_pem_public_key(pem.replace("\\n", "\n").encode())
    if not isinstance(key, Ed25519PublicKey):
        raise LicenseError("验签公钥不是 Ed25519 公钥")
    return key


def parse(text: str) -> License:
    text = "".join(text.split())
    parts = text.split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise LicenseError("授权文件格式不正确")
    key = public_key()
    if key is None:
        raise LicenseError("系统未配置授权验签公钥（LICENSE_PUBLIC_KEY）")
    payload = _b64d(parts[1])
    try:
        key.verify(_b64d(parts[2]), f"{PREFIX}.{parts[1]}".encode())
    except (InvalidSignature, ValueError) as exc:
        raise LicenseError("授权文件签名无效（可能被篡改或不是本产品签发）") from exc
    try:
        data = json.loads(payload)
        lic = License(**{k: v for k, v in data.items() if k in License.__dataclass_fields__})
    except (ValueError, TypeError) as exc:
        raise LicenseError("授权文件内容无法识别") from exc
    if lic.edition not in EDITIONS:
        raise LicenseError("未知的授权版本")
    return lic


def sign(private: Ed25519PrivateKey, lic: License) -> str:
    body = _b64e(json.dumps(asdict(lic), ensure_ascii=False, separators=(",", ":")).encode())
    sig = private.sign(f"{PREFIX}.{body}".encode())
    return f"{PREFIX}.{body}.{_b64e(sig)}"


def status(text: str, active_users: int) -> dict:
    """当前授权状态，供管理后台展示与座席检查。"""
    s = get_settings()
    if not text and s.license_file and Path(s.license_file).is_file():
        text = Path(s.license_file).read_text()
    out: dict = {"licensed": False, "active_users": active_users, "enforce": s.license_enforce}
    if text:
        try:
            lic = parse(text)
            out.update(licensed=not lic.expired, expired=lic.expired, **asdict(lic),
                       edition_name=EDITIONS[lic.edition], seat_limit=lic.seats or None)
            if lic.expires_at:
                out["days_left"] = (datetime.fromisoformat(lic.expires_at).replace(tzinfo=UTC) - datetime.now(UTC)).days
            return out
        except LicenseError as exc:
            out["error"] = str(exc)
    out["seat_limit"] = s.unlicensed_seats if s.license_enforce else None
    out["edition_name"] = "未激活"
    return out


def seats_left(info: dict) -> int | None:
    """还能启用的账号数；None 表示不限。过期的授权按未授权处理。"""
    s = get_settings()
    if info.get("licensed"):
        limit = info.get("seat_limit")
    elif s.license_enforce:
        limit = s.unlicensed_seats
    else:
        return None
    return None if not limit else max(0, limit - info["active_users"])


# ---------------------------------------------------------------- 厂商侧命令行


def _cli(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.license")
    sub = ap.add_subparsers(dest="cmd", required=True)
    kg = sub.add_parser("keygen", help="生成签名密钥对")
    kg.add_argument("--out", default="vendor")
    iss = sub.add_parser("issue", help="签发授权")
    iss.add_argument("--key", required=True)
    iss.add_argument("--customer", required=True)
    iss.add_argument("--seats", type=int, default=0, help="座席数，0 表示不限")
    iss.add_argument("--days", type=int, default=0, help="有效天数，0 表示永久")
    iss.add_argument("--edition", default="enterprise", choices=list(EDITIONS))
    iss.add_argument("--features", default="")
    show = sub.add_parser("show", help="校验并显示授权文件")
    show.add_argument("file")
    args = ap.parse_args(argv)
    if args.cmd == "keygen":
        key = Ed25519PrivateKey.generate()
        Path(f"{args.out}.key").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        Path(f"{args.out}.pub").write_bytes(key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        Path(f"{args.out}.key").chmod(0o600)
        print(f"已生成 {args.out}.key（私钥，离线保管）与 {args.out}.pub（公钥，配置到 LICENSE_PUBLIC_KEY）")
    elif args.cmd == "issue":
        key = serialization.load_pem_private_key(Path(args.key).read_bytes(), password=None)
        now = datetime.now(UTC)
        lic = License(
            customer=args.customer, edition=args.edition, seats=args.seats, issued_at=now.date().isoformat(),
            expires_at=(now + timedelta(days=args.days)).date().isoformat() if args.days else None,
            license_id=str(uuid.uuid4()), features=[f for f in args.features.split(",") if f],
        )
        print(sign(key, lic))
    else:
        print(json.dumps(asdict(parse(Path(args.file).read_text())), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _cli(sys.argv[1:])
