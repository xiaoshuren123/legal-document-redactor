# -*- coding: utf-8 -*-
"""mapping schema v2 加密文件的公开行为测试。"""

import pytest

from src.crypto import (
    decrypt_mapping,
    decrypt_mapping_v2,
    encrypt_mapping,
    encrypt_mapping_v2,
)
from src.review import MappingData, MappingGroup, MappingOccurrence


def sample_mapping() -> MappingData:
    return MappingData(
        groups=(
            MappingGroup(
                group_id="g1",
                token="[[LDMP_PERSON_1234ABCD]]",
                display_alias="当事人A",
                category="PERSON",
                occurrences=(
                    MappingOccurrence(
                        block_id="txt-body",
                        format="txt",
                        path="txt/body",
                        source_start=4,
                        source_end=7,
                        original="测试甲",
                    ),
                ),
            ),
        )
    )


def test_mapping_v2_encrypts_schema_and_uses_versioned_kdf_parameters():
    password = "Correct-Horse-2026!"
    encrypted = encrypt_mapping_v2(
        sample_mapping(),
        document={"name": "模拟合同.txt", "format": "txt"},
        password=password,
    )

    assert encrypted[:5] == b"LDMP\x02"
    assert int.from_bytes(encrypted[5:9], "big") >= 600_000
    assert "测试甲".encode("utf-8") not in encrypted

    decrypted = decrypt_mapping_v2(encrypted, password)
    assert decrypted.mapping == sample_mapping()
    assert decrypted.document == {"name": "模拟合同.txt", "format": "txt"}
    assert decrypted.schema_version == 2


def test_mapping_v2_accepts_any_nonempty_local_password():
    encrypted = encrypt_mapping_v2(
        sample_mapping(),
        document={"name": "模拟合同.txt", "format": "txt"},
        password="1",
    )
    assert decrypt_mapping_v2(encrypted, "1").mapping == sample_mapping()


def test_mapping_v2_rejects_empty_password():
    with pytest.raises(ValueError, match="密码不能为空"):
        encrypt_mapping_v2(
            sample_mapping(),
            document={"name": "模拟合同.txt", "format": "txt"},
            password="",
        )


def test_mapping_v2_wrong_password_and_tampering_have_identical_errors():
    encrypted = encrypt_mapping_v2(
        sample_mapping(),
        document={"name": "模拟合同.txt", "format": "txt"},
        password="Correct-Horse-2026!",
    )
    tampered = encrypted[:-1] + bytes([encrypted[-1] ^ 1])

    messages = []
    for data, password in [
        (encrypted, "Wrong-Password-2026!"),
        (tampered, "Correct-Horse-2026!"),
    ]:
        with pytest.raises(ValueError) as exc_info:
            decrypt_mapping_v2(data, password)
        messages.append(str(exc_info.value))

    assert messages == ["密码错误，或文件已被篡改。"] * 2


def test_v1_mapping_remains_readable_for_migration():
    legacy = encrypt_mapping(
        {"当事人A": "测试甲"},
        {"原文件": "模拟合同.txt"},
        "legacy-password",
    )

    assert decrypt_mapping(legacy, "legacy-password")["mapping"] == {
        "当事人A": "测试甲"
    }
