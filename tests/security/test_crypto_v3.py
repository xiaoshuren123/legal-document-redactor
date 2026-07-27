# -*- coding: utf-8 -*-

from src.crypto import decrypt_mapping_any, encrypt_mapping_v3
from src.review import (
    MappingData,
    MappingGroup,
    MappingOccurrence,
    ReplacementMode,
)


def test_v3_encrypted_mapping_preserves_readable_alias_restore_metadata():
    mapping = MappingData(
        groups=(
            MappingGroup(
                group_id="group-1",
                token="[[LDMP_PERSON_A1B2C3D4]]",
                display_alias="张三",
                category="PERSON",
                occurrences=(
                    MappingOccurrence(
                        block_id="txt-body",
                        format="txt",
                        path="txt/body",
                        source_start=4,
                        source_end=7,
                        original="赵小芳",
                        output_start=4,
                        output_end=11,
                    ),
                ),
                replacement_mode=ReplacementMode.MARKED_ALIAS,
                marker="P01",
                replacement_text="张三〔P01〕",
            ),
        ),
        schema_version=3,
    )

    encrypted = encrypt_mapping_v3(mapping, {"format": "txt"}, "1")
    envelope = decrypt_mapping_any(encrypted, "1")

    assert encrypted.startswith(b"LDMP\x03")
    assert "赵小芳".encode() not in encrypted
    assert envelope.schema_version == 3
    assert envelope.mapping == mapping

