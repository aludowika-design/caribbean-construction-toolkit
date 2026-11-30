"""PII masking: real values never appear in masked text and come back only on unmask."""
from engine import redact


def test_mask_and_unmask_roundtrip():
    m = {"names": ["Jan de Vries"], "tokens": {}}
    src = ("Client Jan de Vries, jan.devries@example.com, tel +599 9 123 4567, "
           "passport NX1234567, IBAN NL91ABNA0417164300.")
    masked = redact.mask(src, m)
    for secret in ("Jan de Vries", "jan.devries@example.com", "123 4567", "NX1234567", "NL91ABNA0417164300"):
        assert secret not in masked
    assert "[CLIENT_1]" in masked and "[EMAIL_1]" in masked and "[IBAN_1]" in masked
    assert redact.unmask(masked, m) == src


def test_same_value_same_token():
    m = {"names": [], "tokens": {}}
    out = redact.mask("a@b.com and again a@b.com", m)
    assert out.count("[EMAIL_1]") == 2 and len(m["tokens"]) == 1
