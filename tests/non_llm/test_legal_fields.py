"""Development regressions. All names, addresses and account examples are synthetic."""
import pytest

from src.engine.recognizer import StubRecognizer
from src.engine.types import RecognitionCandidate
from src.engines.detect import detect_entities
from src.engines.redact import redact_text, restore_text


@pytest.mark.parametrize("text, wanted", [
    ("The license goes to Irises Vale LLC. Irises Vale LLC accepts.", ["Irises Vale LLC"] * 2),
    ("Auditor Emmy Finch reviewed the lot. Emmy Finch reported.", ["Emmy Finch"] * 2),
    ("Buyer: River Moon Inc. / Seller: Bright Wire Ltd.", ["River Moon Inc.", "Bright Wire Ltd."]),
    ("Contact: Ada O’Fair; phone (212) 555-0120.", ["Ada O’Fair", "(212) 555-0120"]),
    ("Service address: 12 Long Lane, Sample, ZZ 00000.", ["12 Long Lane, Sample, ZZ 00000"]),
    ("送达至虚拟市云泽区映月巷8号B座201室，收件人冉星原。", ["虚拟市云泽区映月巷8号B座201室", "冉星原"]),
    ("原告尹星芒诉被告拟月线材有限公司一案，尹星芒提出。", ["尹星芒", "拟月线材有限公司", "尹星芒"]),
])
def test_field_boundaries_survive_normalization(text, wanted):
    masked = redact_text(text, engine="non_llm", require_models=False)
    assert [row["original"] for row in masked.mapping["groups"]] == wanted
    assert masked.mutation_ok
    assert restore_text(masked.redacted_text, masked.mapping) == text


def test_partial_ner_hit_does_not_own_a_labeled_field():
    text = "Inspector Mara North signed."
    start = text.index("North")
    fragment = RecognitionCandidate("North", start, start + 5, "PERSON", "model", ("model:stub",), .99)
    result = detect_entities(text, engine="non_llm", recognizer=StubRecognizer((fragment,)))
    assert [(s.text, s.category) for s in result.spans] == [("Mara North", "PERSON")]


def test_whitelist_and_public_law_are_respected():
    text = "Applicant: Pure Sky LLC. See Exhibit A. Refer to Article Five."
    result = detect_entities(text, engine="non_llm", require_models=False, whitelist=["Pure Sky LLC"])
    assert not result.spans


@pytest.mark.parametrize("label", ["Payee", "Cardholder", "Name on card", "Contact person"])
def test_card_contact_does_not_only_mask_the_surname(label):
    text = f"{label}: Quinn Farrow; Telephone: +44 7700 900123."
    result = redact_text(text, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == ["Quinn Farrow", "+44 7700 900123"]


def test_international_phone_keeps_prefix_and_stops_at_next_field():
    text = "联系电话：+44 20 7946 0011\n金额：135。"
    result = redact_text(text, engine="non_llm", require_models=False)
    assert result.mapping["groups"][0]["original"] == "+44 20 7946 0011"
    assert "金额：135。" in result.redacted_text


def test_explicit_court_preset_excludes_public_refs_only():
    text = "样品序列号为 120000000000000012。证件号 000000199104030006。公开编号：CN 112233445 A。"
    default = redact_text(text, engine="non_llm", require_models=False)
    shared = redact_text(text, engine="non_llm", require_models=False, preset_id="court_sharing")
    assert "120000000000000012" not in default.redacted_text
    assert "120000000000000012" in shared.redacted_text
    assert "CN 112233445 A" in shared.redacted_text
    assert "000000199104030006" not in shared.redacted_text


@pytest.mark.parametrize("text,expected", [
    ("Service address: 32 Mocking Court, South Haven, ZZ 00000.", ["32 Mocking Court, South Haven, ZZ 00000"]),
    ("The Supreme Court of the United States.", []),
    ("申请人：王明，联系人：王明江。", ["王明", "王明江"]),
    ("申请人认为，权利人表示同意。申请人应当提交。", []),
    ("Applicant: North Ocean Advanced Industrial Engineering International Limited.",
     ["North Ocean Advanced Industrial Engineering International Limited"]),
])
def test_strong_fields_do_not_suppress_public_or_longer_values(text,expected):
    result = redact_text(text, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == expected


def test_repeated_short_name_cannot_shorten_a_company():
    text = "姓名：钱南。申请人：钱南科技有限公司。"
    result = redact_text(text, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == ["钱南", "钱南科技有限公司"]


def test_abbreviated_street_and_unit():
    text = "Address: 12 Ulmo St., Unit 4, Grove, ZZ 00000."
    result = redact_text(text, engine="non_llm", require_models=False)
    assert result.mapping["groups"][0]["original"] == text[9:-1]


@pytest.mark.parametrize("public", ["Article 12 Supreme Court decisions", "File 5 United States District Court orders",
                                    "Consent for Data Protection", "Notice to All Employees", "Refer to General Conditions"])
def test_public_heading_is_not_a_party_or_street(public):
    from src.engine.legal_fields import field_candidates
    assert not list(field_candidates(public, "en"))


@pytest.mark.parametrize("label, value", [
    ("注册地址：", "美国某州市北巷14号三楼，邮编98000"),
    ("送达地点：", "加拿大虚拟省澜市语路9号233室 A1B 2C3"),
    ("Home address: ", "Floor 3, 9 Mocking Walk, London AB2 1CD, United Kingdom"),
    ("Registered office: ", "Unit B, 58 Example Court, Sample, ZZ 00001, USA"),
    ("Mailing address: ", "96 Example Mews, Testville, ON A1B 2C3, Canada"),
    ("Interviewee: ", "Hope Banks"),
    ("Inventor — ", "Annie Lark"),
    ("Attorney of record: ", "Simon Vale"),
])
def test_contact_fields_keep_units_and_postcodes(label, value):
    text = label + value + "\nPlease reply within 8 days."
    result = redact_text(text, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == [value]
    assert restore_text(result.redacted_text, result.mapping) == text


def test_reporting_verb_is_not_part_of_a_name_and_exact_ner_is_preserved():
    text = "经办人陈星语已确认收悉。"
    item = RecognitionCandidate("陈星语", 3, 6, "PERSON", "model", ("model:stub",), .91)
    result = detect_entities(text, engine="non_llm", recognizer=StubRecognizer((item,)))
    assert [(s.text, "ner" in s.provenance) for s in result.spans] == [("陈星语", True)]


@pytest.mark.parametrize("street", ["51 Starling Vale, York, UK", "22 Willow Hill, West Lake, TX"])
def test_city_and_region_without_postcode(street):
    text = f"Requestor: Astra Plum | Address: {street}\nFile within 3 days."
    result = redact_text(text, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == ["Astra Plum", street]
    assert "File within 3 days." in result.redacted_text


@pytest.mark.parametrize("label, address, next_field", [
    ("寄送地址：", "星雾市北川区翎月路8号", "｜电话："),
    ("Mailing address: ", "742 Bronze Road, Lake Grove", " / Email: "),
    ("Address: ", "2 Iris Place, Blue Valley", "\nPhone: "),
    ("Address: ", "14 Crescent Street", ", Contact: "),
])
def test_address_stops_at_the_next_form_label(label, address, next_field):
    result = redact_text(label + address + next_field, engine="non_llm", require_models=False)
    assert [v["original"] for v in result.mapping["groups"]] == [address]


def test_missing_values_are_not_people_or_addresses():
    text = "姓名：未填写　电话：待补\nWitness name: pending\nAddress: unavailable\n姓名：罗寒星"
    guessed = []
    for value, category in (("Witness name", "PERSON"), ("Address", "ADDRESS"), ("unavailable", "ADDRESS")):
        start = text.index(value)
        guessed.append(RecognitionCandidate(value, start, start + len(value), category, "model", ("model:stub",), .9))
    report = detect_entities(text, engine="non_llm", recognizer=StubRecognizer(tuple(guessed)))
    assert [s.text for s in report.spans] == ["罗寒星"]
