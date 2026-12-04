import pytest
from app.main import EventIn


def test_event_schema_rejects_unknown_fields():
    with pytest.raises(Exception):
        EventIn.model_validate(
            {
                "event_id": "a",
                "call_id": "b",
                "tenant_id": "t",
                "sequence_number": 1,
                "timestamp": "2026-01-01T00:00:00Z",
                "event_type": "utterance",
                "actor": "customer",
                "extra": 1,
            }
        )
