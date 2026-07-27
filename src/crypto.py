# -*- coding: utf-8 -*-
"""
脱敏工具 - 映射表加密模块

映射表是"可逆脱敏"的安全命脉：它记录了 脱敏词 -> 原文 的对应关系，
丢了映射表就还原不了终稿，泄露了映射表等于脱敏白做。

本模块用 cryptography 库的 Fernet（AES-128-CBC + HMAC-SHA256）：
  - 密码经 PBKDF2-HMAC-SHA256 派生为密钥（加盐，迭代，抗暴力破解）
  - 加密后的内容自带完整性校验，被篡改会解密失败
  - 整个过程纯本地，密码不落盘、不联网

两代加密路径：
  - **v2（当前主线）**：encrypt_mapping_v2 / decrypt_mapping_v2
    每文件纯随机 16 字节盐 + 60 万次 PBKDF2，迭代次数写入文件头；
    生产脱敏/还原链路（workflow_registry、各 *_workflow、GUI）只用 v2。
  - **v1（已退役，保留兼容）**：encrypt_mapping / decrypt_mapping
    固定应用盐 + 48 万次迭代；encrypt_mapping 已 deprecated，新表禁用；
    decrypt_mapping 保留以解密历史 v1 映射表，供数据迁移。
"""

import json
import base64
import os
import warnings
from dataclasses import dataclass
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .review import MappingData, MappingGroup, MappingOccurrence, ReplacementMode


# v1 固定盐（已退役，仅保留以解密历史 v1 映射表）。
# 历史上 v1 用"固定盐 + 每文件随机文件盐"组合；v2 已改为每文件纯随机盐
# （见 _derive_key_v2），不再依赖此固定盐。这里保留是因为 decrypt_mapping
# 解密旧 v1 映射表时仍需要它——删除会导致历史映射表永久无法解密。
# 新映射表必须走 encrypt_mapping_v2，禁止再用 v1 加密路径。
_APP_SALT = b"legal-desensitize-v1-salt-do-not-change"

# PBKDF2 迭代次数：OWASP 2023 建议 60 万次（SHA256），
# 这里取 48 万次，兼顾启动速度与安全性。
_ITERATIONS = 480_000

_V2_ITERATIONS = 600_000
_V2_HEADER_SIZE = 25  # magic(4) + version(1) + iterations(4) + salt(16)
_V2_MAX_ITERATIONS = 5_000_000


@dataclass(frozen=True)
class MappingEnvelopeV2:
    mapping: MappingData
    document: dict
    created_at: str
    schema_version: int = 2


@dataclass(frozen=True)
class MappingEnvelope:
    mapping: MappingData
    document: dict
    created_at: str
    schema_version: int


def _derive_key(password: str, file_salt: bytes) -> bytes:
    """用密码 + 文件盐派生 Fernet 密钥"""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_APP_SALT + file_salt,
        iterations=_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _derive_key_v2(password: str, file_salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=file_salt,
        iterations=iterations,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _validate_strong_password(password: str) -> None:
    """校验本地映射表口令；产品约束仅要求非空。"""
    if not password:
        raise ValueError("密码不能为空。")


def encrypt_mapping_v2(
    mapping: MappingData,
    document: dict,
    password: str,
) -> bytes:
    """使用版本化 KDF 参数和 mapping schema v2 加密映射。"""
    if mapping.schema_version != 2:
        raise ValueError("mapping schema 必须为 v2。")
    if not isinstance(document, dict) or not document.get("format"):
        raise ValueError("document 元数据必须包含 format。")
    _validate_strong_password(password)

    file_salt = os.urandom(16)
    key = _derive_key_v2(password, file_salt, _V2_ITERATIONS)
    payload = {
        "schema_version": 2,
        "document": document,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "groups": [_mapping_group_to_dict(group) for group in mapping.groups],
    }
    plaintext = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    token = Fernet(key).encrypt(plaintext)
    return (
        b"LDMP"
        + b"\x02"
        + _V2_ITERATIONS.to_bytes(4, "big")
        + file_salt
        + token
    )


def encrypt_mapping_v3(
    mapping: MappingData,
    document: dict,
    password: str,
) -> bytes:
    """加密可读假名 mapping schema v3。"""
    if mapping.schema_version != 3:
        raise ValueError("mapping schema 必须为 v3。")
    if not isinstance(document, dict) or not document.get("format"):
        raise ValueError("document 元数据必须包含 format。")
    _validate_strong_password(password)
    file_salt = os.urandom(16)
    key = _derive_key_v2(password, file_salt, _V2_ITERATIONS)
    payload = {
        "schema_version": 3,
        "document": document,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "groups": [_mapping_group_to_dict_v3(group) for group in mapping.groups],
    }
    plaintext = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    token = Fernet(key).encrypt(plaintext)
    return (
        b"LDMP"
        + b"\x03"
        + _V2_ITERATIONS.to_bytes(4, "big")
        + file_salt
        + token
    )


def encrypt_mapping_current(
    mapping: MappingData,
    document: dict,
    password: str,
) -> bytes:
    """按 mapping schema 选择当前加密容器；v2 仅用于历史长 Token 兼容。"""
    if mapping.schema_version == 2:
        return encrypt_mapping_v2(mapping, document, password)
    if mapping.schema_version == 3:
        return encrypt_mapping_v3(mapping, document, password)
    raise ValueError("映射表 schema 不受支持。")


def decrypt_mapping_v2(data: bytes, password: str) -> MappingEnvelopeV2:
    """解密并严格解析 mapping schema v2。"""
    if len(data) <= _V2_HEADER_SIZE or data[:5] != b"LDMP\x02":
        raise ValueError("不是有效的 v2 映射表文件。")
    iterations = int.from_bytes(data[5:9], "big")
    if not _V2_ITERATIONS <= iterations <= _V2_MAX_ITERATIONS:
        raise ValueError("映射表 KDF 参数不受支持。")
    file_salt = data[9:25]
    token = data[25:]
    key = _derive_key_v2(password, file_salt, iterations)
    try:
        plaintext = Fernet(key).decrypt(token)
    except InvalidToken as exc:
        raise ValueError("密码错误，或文件已被篡改。") from exc

    try:
        payload = json.loads(plaintext.decode("utf-8"))
        if payload.get("schema_version") != 2:
            raise ValueError
        document = payload["document"]
        created_at = payload["created_at"]
        groups = tuple(_mapping_group_from_dict(item) for item in payload["groups"])
        if not isinstance(document, dict) or not isinstance(created_at, str):
            raise ValueError
        mapping = MappingData(groups=groups, schema_version=2)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("映射表 schema v2 无效。") from exc
    return MappingEnvelopeV2(
        mapping=mapping,
        document=document,
        created_at=created_at,
    )


def decrypt_mapping_v3(data: bytes, password: str) -> MappingEnvelope:
    """解密并严格解析 mapping schema v3。"""
    if len(data) <= _V2_HEADER_SIZE or data[:5] != b"LDMP\x03":
        raise ValueError("不是有效的 v3 映射表文件。")
    iterations = int.from_bytes(data[5:9], "big")
    if not _V2_ITERATIONS <= iterations <= _V2_MAX_ITERATIONS:
        raise ValueError("映射表 KDF 参数不受支持。")
    file_salt = data[9:25]
    key = _derive_key_v2(password, file_salt, iterations)
    try:
        plaintext = Fernet(key).decrypt(data[25:])
    except InvalidToken as exc:
        raise ValueError("密码错误，或文件已被篡改。") from exc
    try:
        payload = json.loads(plaintext.decode("utf-8"))
        if payload.get("schema_version") != 3:
            raise ValueError
        document = payload["document"]
        created_at = payload["created_at"]
        groups = tuple(_mapping_group_from_dict_v3(item) for item in payload["groups"])
        if not isinstance(document, dict) or not isinstance(created_at, str):
            raise ValueError
        mapping = MappingData(groups=groups, schema_version=3)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("映射表 schema v3 无效。") from exc
    return MappingEnvelope(mapping, document, created_at, 3)


def decrypt_mapping_any(data: bytes, password: str) -> MappingEnvelope:
    """统一读取当前 v3 与历史 v2 映射；不改变 v2 的严格语义。"""
    version = data[:5]
    if version == b"LDMP\x03":
        return decrypt_mapping_v3(data, password)
    if version == b"LDMP\x02":
        envelope = decrypt_mapping_v2(data, password)
        return MappingEnvelope(
            envelope.mapping,
            envelope.document,
            envelope.created_at,
            2,
        )
    raise ValueError("映射表版本不受支持；仅支持 v2/v3。")


def _mapping_group_to_dict(group: MappingGroup) -> dict:
    return {
        "group_id": group.group_id,
        "token": group.token,
        "display_alias": group.display_alias,
        "category": group.category,
        "original_values": list(group.original_values),
        "occurrences": [
            {
                "block_id": item.block_id,
                "format": item.format,
                "path": item.path,
                "source_start": item.source_start,
                "source_end": item.source_end,
                "original": item.original,
            }
            for item in group.occurrences
        ],
    }


def _mapping_group_from_dict(data: dict) -> MappingGroup:
    occurrences = tuple(
        MappingOccurrence(
            block_id=item["block_id"],
            format=item["format"],
            path=item["path"],
            source_start=item["source_start"],
            source_end=item["source_end"],
            original=item["original"],
        )
        for item in data["occurrences"]
    )
    return MappingGroup(
        group_id=data["group_id"],
        token=data["token"],
        display_alias=data["display_alias"],
        category=data["category"],
        occurrences=occurrences,
    )


def _mapping_group_to_dict_v3(group: MappingGroup) -> dict:
    return {
        "group_id": group.group_id,
        "token": group.token,
        "display_alias": group.display_alias,
        "category": group.category,
        "replacement_mode": ReplacementMode(group.replacement_mode).value,
        "marker": group.marker,
        "replacement_text": group.emitted_text,
        "occurrences": [
            {
                "block_id": item.block_id,
                "format": item.format,
                "path": item.path,
                "source_start": item.source_start,
                "source_end": item.source_end,
                "original": item.original,
                "output_start": item.output_start,
                "output_end": item.output_end,
            }
            for item in group.occurrences
        ],
    }


def _mapping_group_from_dict_v3(data: dict) -> MappingGroup:
    occurrences = tuple(
        MappingOccurrence(
            block_id=item["block_id"],
            format=item["format"],
            path=item["path"],
            source_start=item["source_start"],
            source_end=item["source_end"],
            original=item["original"],
            output_start=item["output_start"],
            output_end=item["output_end"],
        )
        for item in data["occurrences"]
    )
    return MappingGroup(
        group_id=data["group_id"],
        token=data["token"],
        display_alias=data["display_alias"],
        category=data["category"],
        occurrences=occurrences,
        replacement_mode=ReplacementMode(data["replacement_mode"]),
        marker=data["marker"],
        replacement_text=data["replacement_text"],
    )


def encrypt_mapping(mapping: dict, meta: dict, password: str) -> bytes:
    """加密映射表（v1，已退役）。

    .. deprecated::
        v1 加密路径使用固定应用盐 + 48 万次 PBKDF2，安全性弱于 v2
        （v2 用纯随机文件盐 + 60 万次迭代 + 头部写入迭代次数）。
        **新映射表必须改用** :func:`encrypt_mapping_v2`，对应走 schema v2
        与严格工作流。本函数保留仅供：

          - 兼容性测试 ``tests/security/test_crypto_v2.py::
            test_v1_mapping_remains_readable_for_migration`` 构造 legacy 测试数据；
          - 历史遗留代码路径（已全部迁移完毕）。

        调用本函数会触发 :class:`DeprecationWarning`。

    参数:
        mapping  脱敏词 -> 原文 的字典，例如 {"当事人A": "张三", "公司A": "XX公司"}
        meta     元信息字典（原文件名、操作人、时间等），明文存储以便识别
        password 用户设置的密码

    返回:
        bytes，可直接写入 .enc 文件。文件格式：
        [4字节魔数] [1字节版本] [16字节文件盐] [加密载荷]
    """
    warnings.warn(
        "encrypt_mapping 是 v1 已退役路径，新映射表必须改用 encrypt_mapping_v2。",
        DeprecationWarning,
        stacklevel=2,
    )
    file_salt = os.urandom(16)
    key = _derive_key(password, file_salt)
    fernet = Fernet(key)

    # 只加密 mapping 内容；meta 明文（不含敏感原文）
    payload = {
        "meta": {
            **(meta or {}),
            "encrypted_at": datetime.now().isoformat(timespec="seconds"),
        },
        "mapping": mapping,
    }
    token = fernet.encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    # 组装文件头 + 载荷
    magic = b"LDMP"  # Legal Desensitize Mapping
    version = b"\x01"
    return magic + version + file_salt + token


def decrypt_mapping(data: bytes, password: str) -> dict:
    """解析 v1 映射表（保留以兼容历史映射表，新表请用 decrypt_mapping_v2）。

    本函数仅用于解密 v1 时期（encrypt_mapping）生成的历史映射表，便于
    数据迁移。**新映射表一律是 v2 格式，生产还原链路（gui.RestoreWindow、
    workflow_registry）只调用 decrypt_mapping_v2，从不经过这里。**

    参数:
        data     encrypt_mapping 返回的字节，或 .enc 文件读出的内容
        password 用户密码

    返回:
        {"meta": {...}, "mapping": {...}}

    异常:
        ValueError  密码错误或文件损坏（消息中文，供 GUI 直接展示）
    """
    if len(data) < 21 or data[:4] != b"LDMP":
        raise ValueError("不是有效的映射表文件（文件头不匹配）。")

    if data[4:5] != b"\x01":
        raise ValueError("映射表文件版本不支持。")

    file_salt = data[5:21]
    token = data[21:]

    key = _derive_key(password, file_salt)
    fernet = Fernet(key)

    try:
        plaintext = fernet.decrypt(token)
    except InvalidToken:
        raise ValueError("密码错误，或文件已被篡改。")

    return json.loads(plaintext.decode("utf-8"))


# 注：历史上的 write_encrypted_file / read_encrypted_file（v1 加密路径的薄封装）
# 已移除——它们是 encrypt_mapping / decrypt_mapping 之上零额外逻辑的文件读写
# 便捷函数，且全项目无任何引用。新代码请直接用 encrypt_mapping_v2 +
# Path.write_bytes；如需恢复可从 git 历史取回。
