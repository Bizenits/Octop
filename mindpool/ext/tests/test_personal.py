"""Personal mode connected with a company account: bundle and grants."""

from __future__ import annotations

from mindpool_ext.server.policy import PersonalPolicy, WorkPolicy, build_bundle


def test_work_bundle_is_unchanged_by_personal_fields() -> None:
    b = build_bundle(WorkPolicy(), 1, [], "/gw", user_id=7)
    assert b["mode"] == "work"
    assert b["upload_records"] is True
    assert b["lock_model_settings"] is True


def test_personal_defaults_company_models_only_and_usage_only() -> None:
    p = PersonalPolicy()
    assert p.upload_records is False
    assert p.approval_tools == []
    b = build_bundle(p, 3, [], "/gw", user_id=7)
    assert b["mode"] == "personal"
    assert b["upload_records"] is False
    assert b["own_keys"] is False
    assert b["lock_model_settings"] is True
    assert "个人模式" in b["notice"]["text"]


def test_own_key_grants_per_person_or_everyone() -> None:
    p = PersonalPolicy(own_key_users=[7])
    assert build_bundle(p, 1, [], "/gw", user_id=7)["lock_model_settings"] is False
    assert build_bundle(p, 1, [], "/gw", user_id=8)["lock_model_settings"] is True
    everyone = PersonalPolicy(allow_own_keys=True)
    assert build_bundle(everyone, 1, [], "/gw", user_id=8)["own_keys"] is True
