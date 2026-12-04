from app.main import Call, Event, Action, Finding


def test_database_models_have_unique_event_sequence_constraint():
    constraints = {c.name for c in Event.__table__.constraints}
    assert "uq_call_seq" in constraints
    assert Call.__table__.primary_key.columns.keys() == ["call_id"]
    assert Action.__table__.primary_key.columns.keys() == ["action_id"]
    assert Finding.__table__.primary_key.columns.keys() == ["finding_id"]
