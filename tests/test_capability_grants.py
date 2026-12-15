"""Adversarial checks of immutable exact scope and durable one-use authority."""
from datetime import datetime, timedelta, UTC
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import pytest
from config import get_config
from db.session import get_db_session, init_db
from db.models import CapabilityGrant
from services.capability import CapabilityService, CapabilityError, approval_digest
from services.ledger import DecisionLedger, KillSwitch, set_shared_instances, reset_shared_instances
from services.operator_line import OperatorLine
from tests.grant_helpers import make_scope, approve_scope, execution_kwargs, mint_scoped


@pytest.fixture
def authority(tmp_path, monkeypatch):
    init_db()
    ledger = DecisionLedger(path=str(tmp_path / 'ledger.jsonl'))
    set_shared_instances(ledger=ledger, kill_switch=KillSwitch(ledger=ledger))
    monkeypatch.setattr(get_config(), 'LIVE', True)  # synthetic authority test; no adapter exists
    import runner
    monkeypatch.setattr(runner.crisis_service, 'is_paused', lambda: False)
    yield ledger, CapabilityService(ledger), OperatorLine(ledger=ledger)
    reset_shared_instances()


def mint(authority, **scope_changes):
    ledger, service, line = authority
    with get_db_session() as session:
        return mint_scoped(service, session, line, make_scope(**scope_changes))


def consume(service, grant, **changes):
    args = {**execution_kwargs(grant), **changes}
    action = args.pop('action_type', grant.action_type)
    resource = args.pop('resource', grant.resource)
    with get_db_session() as session:
        return service.validate_and_consume(session, grant.id, action, resource, **args)


@pytest.mark.parametrize('status', ['pending', 'held', 'expired', 'rejected'])
def test_unapproved_request_never_mints(authority, status):
    ledger, service, line = authority
    with get_db_session() as session:
        req = line.request_approval(session, kind='publish', summary='pending', payload={'execution_scope':make_scope()})
        req.status = status
        with pytest.raises(CapabilityError, match='approval_not_approved'):
            service.mint_from_approval(session, req.id, 'publish_post', 'post', 'draft-1')
    assert ledger.replay('capability_granted') == []


def test_empty_legacy_scope_is_not_authority(authority):
    _, service, line = authority
    with get_db_session() as session:
        req = line.request_approval(session, kind='publish', summary='anything')
        line.handle_command(session, f'YES {req.code}', operator_identity='admin')
        with pytest.raises(CapabilityError, match='scope_incomplete'):
            service.mint_from_approval(session, req.id, 'publish_post', 'anything', 'draft-1')


def test_exact_grant_executes_once_and_duplicate_issue_cannot_refresh(authority):
    ledger, service, line = authority
    grant = mint(authority)
    with get_db_session() as session:
        same = service.mint_from_approval(session, grant.approval_request_id, 'publish_post', 'post', 'draft-1')
    assert same.id == grant.id
    consume(service, grant)
    with pytest.raises(CapabilityError, match='exhausted'):
        consume(service, grant)
    with get_db_session() as session:
        replay = service.mint_from_approval(session, grant.approval_request_id, 'publish_post', 'post', 'draft-1')
    assert replay.id == grant.id and replay.uses_consumed == 1
    assert len(ledger.replay('capability_granted')) == 1


@pytest.mark.parametrize('field,value', [('action_type','write.send_dm'),('resource','other'),
    ('resource_type','user'),('platform','mastodon'),('account_lane_id','other-lane'),
    ('account_id','other-account'),('target','other-target'),('payload_sha256','0'*64),
    ('currency','EUR'),('trace_id','other-trace')])
def test_every_execution_parameter_is_bound(authority, field, value):
    ledger, service, _ = authority
    grant = mint(authority)
    with pytest.raises(CapabilityError, match=field+'_mismatch'):
        consume(service, grant, **{field:value})
    assert grant.uses_consumed == 0
    assert ledger.replay('capability_rejected')[-1]['payload']['reason'] == field+'_mismatch'


@pytest.mark.parametrize('field,value', [('platform','mastodon'),('account_lane_id','different'),
    ('account_id','different'),('target','different'),('payload_sha256','f'*64),
    ('resource_type','user'),('currency','EUR'),('trace_id','different')])
def test_mint_cannot_widen_any_approved_scope(authority, field, value):
    _, service, line = authority
    with get_db_session() as session:
        req = approve_scope(session, line, make_scope())
        with pytest.raises(CapabilityError, match='outside_approved_intent'):
            service.mint_from_approval(session, req.id, 'publish_post', 'post', 'draft-1', **{field:value})


@pytest.mark.parametrize('cost', [-1, float('nan'), float('inf'), True, '0'])
def test_invalid_cost_is_never_permission(authority, cost):
    _, service, _ = authority
    grant = mint(authority)
    with pytest.raises(CapabilityError):
        consume(service, grant, cost=cost)
    assert grant.uses_consumed == 0


def test_cost_is_total_budget_across_batch(authority):
    _, service, _ = authority
    grant = mint(authority, uses=3, max_cost=10.0)
    consume(service, grant, cost=6.0)
    with pytest.raises(CapabilityError, match='cost_exceeded'):
        consume(service, grant, cost=5.0)
    consume(service, grant, cost=4.0)
    assert grant.uses_consumed == 2


def test_window_and_expired_approval(authority, monkeypatch):
    from services import capability
    _, service, line = authority
    now = datetime.now(UTC)
    grant = mint(authority, valid_from=(now+timedelta(minutes=5)).isoformat())
    with pytest.raises(CapabilityError, match='not_yet_valid'):
        consume(service, grant)
    monkeypatch.setattr(capability, '_now', lambda: grant.expires_at+timedelta(seconds=1))
    with pytest.raises(CapabilityError, match='expired'):
        consume(service, grant)
    with get_db_session() as session:
        req = approve_scope(session, line, make_scope(resource='second'))
        req.expires_at = now-timedelta(seconds=1)
        with pytest.raises(CapabilityError, match='approval_expired'):
            service.mint_from_approval(session, req.id, 'publish_post', 'post', 'second')


def test_approval_and_grant_tampering_are_rejected(authority):
    _, service, line = authority
    with get_db_session() as session:
        req = approve_scope(session, line, make_scope())
        req.payload['execution_scope']['target'] = 'victim'
        with pytest.raises(CapabilityError, match='altered'):
            service.mint_from_approval(session, req.id, 'publish_post', 'post', 'draft-1')
    grant = mint(authority, resource='other')
    grant.maximum_uses = 99
    with pytest.raises(CapabilityError, match='tampered'):
        consume(service, grant)


def test_forged_approval_status_and_digest_without_receipt_is_not_human(authority):
    _, service, line = authority
    with get_db_session() as session:
        req = line.request_approval(session, kind='publish', summary='forged', payload={'execution_scope':make_scope()})
        req.status, req.decided_by = 'approved', 'admin'
        req.approved_digest = approval_digest(req)
        with pytest.raises(CapabilityError, match='human_decision_receipt_missing'):
            service.mint_from_approval(session, req.id, 'publish_post', 'post', 'draft-1')


def test_revocation_is_idempotent_durable_and_cannot_reissue(authority):
    ledger, service, _ = authority
    grant = mint(authority)
    with get_db_session() as session:
        service.revoke(session, grant.id, reason='stop')
        service.revoke(session, grant.id, reason='again')
        same = service.mint_from_approval(session, grant.approval_request_id, 'publish_post', 'post', grant.resource)
    assert same.id == grant.id
    with pytest.raises(CapabilityError, match='revoked'):
        consume(CapabilityService(DecisionLedger(ledger.path)), grant)
    assert len(ledger.replay('capability_revoked')) == 1


@pytest.mark.parametrize('fault', ['ledger_broken','ledger_unreadable','crisis','crisis_unreadable','disarmed','violation'])
def test_unsafe_or_unknown_state_cannot_consume(authority, monkeypatch, fault):
    import runner
    ledger, service, _ = authority
    grant = mint(authority)
    def fail(): raise OSError('unreadable')
    if fault == 'ledger_broken': monkeypatch.setattr(ledger, 'verify_chain', lambda:(False,1))
    if fault == 'ledger_unreadable': monkeypatch.setattr(ledger, 'verify_chain', fail)
    if fault == 'crisis': monkeypatch.setattr(runner.crisis_service, 'is_paused', lambda:True)
    if fault == 'crisis_unreadable': monkeypatch.setattr(runner.crisis_service, 'is_paused', fail)
    if fault == 'disarmed': monkeypatch.setattr(get_config(), 'LIVE', False)
    if fault == 'violation': ledger.record('constitutional_violation', {'reason':'test'})
    with pytest.raises(CapabilityError): consume(service, grant)
    assert grant.uses_consumed == 0


def test_concurrent_one_use_cannot_succeed_twice(authority):
    ledger, service, _ = authority
    grant = mint(authority)
    def attempt(_):
        try:
            consume(CapabilityService(DecisionLedger(ledger.path)), grant)
            return True
        except CapabilityError:
            return False
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(attempt, range(12)))
    assert results.count(True) == 1
    assert len(ledger.replay('capability_consumed')) == 1
    assert ledger.verify_chain()[0]


def test_object_counter_rollback_cannot_replay_sqlite_authority(authority):
    ledger, service, _ = authority
    grant = mint(authority)
    consume(service, grant)
    grant.uses_consumed, grant.status = 0, 'active'
    with pytest.raises(CapabilityError, match='exhausted'):
        consume(CapabilityService(DecisionLedger(ledger.path)), grant)


def test_decision_without_operator_is_refused_and_does_not_arm(authority):
    _, _, line = authority
    with get_db_session() as session:
        req = line.request_approval(session, kind='publish', summary='pending')
        assert not line.handle_command(session, f'YES {req.code}')['ok']
        assert req.status == 'pending'


def test_operator_edit_rebinds_exact_text_before_digest(authority):
    _, service, line = authority
    from services.execution_scope import payload_hash
    with get_db_session() as session:
        payload={'text':'original'}
        req=line.request_approval(session, kind='publish', summary='edit',
                                   payload={'execution_scope':make_scope(payload=payload),'execution_payload':payload})
        assert line.handle_command(session, f'EDIT {req.code} replacement', operator_identity='admin')['ok']
        grant=service.mint_from_approval(session,req.id,'publish_post','post','draft-1')
    assert grant.payload_sha256 == payload_hash({'text':'replacement'})


def test_cross_process_one_use_is_serialized_in_sqlite(authority):
    import multiprocessing
    ledger, service, _ = authority
    grant = mint(authority)
    context = multiprocessing.get_context('fork')
    start, results = context.Barrier(4), context.Queue()
    def attempt():
        start.wait()
        try:
            consume(CapabilityService(DecisionLedger(ledger.path)), grant)
            results.put('consumed')
        except CapabilityError:
            results.put('refused')
    workers=[context.Process(target=attempt) for _ in range(4)]
    for worker in workers: worker.start()
    for worker in workers:
        worker.join(10)
        assert worker.exitcode == 0
    outcomes=[results.get(timeout=2) for _ in workers]
    assert outcomes.count('consumed') == 1
    assert len(ledger.replay('capability_consumed')) == 1
    assert ledger.verify_chain()[0]


def test_failed_receipt_disarms_without_consuming_or_self_rearming(authority, monkeypatch):
    ledger, service, _ = authority
    grant = mint(authority)
    original=ledger.record
    def failure(event,payload=None):
        if event=='capability_consumed': raise OSError('ledger disk full')
        return original(event,payload)
    monkeypatch.setattr(ledger,'record',failure)
    with pytest.raises(CapabilityError): consume(service,grant)
    assert get_config().LIVE is False
    assert grant.uses_consumed == 0
    monkeypatch.setattr(ledger,'record',original)
    with pytest.raises(CapabilityError,match='disarmed'): consume(service,grant)


def test_deleted_ledger_does_not_turn_authority_into_fresh_genesis(authority):
    from pathlib import Path
    ledger, service, _ = authority
    grant=mint(authority)
    Path(ledger.path).unlink()
    with pytest.raises(CapabilityError,match='receipt_missing'):
        consume(service,grant)
    assert grant.uses_consumed == 0


def test_changed_sqlite_scope_with_original_digest_is_rejected(authority):
    import json
    ledger, service, _ = authority
    grant=mint(authority)
    with sqlite3.connect(ledger.path+'.authority.sqlite3') as db:
        row=db.execute('SELECT scope FROM grants WHERE id=?',(grant.id,)).fetchone()
        scope=json.loads(row[0]); scope['target']='not-approved'
        db.execute('UPDATE grants SET scope=? WHERE id=?',(json.dumps(scope),grant.id))
    with pytest.raises(CapabilityError,match='persisted_scope_tampered'):
        consume(service,grant,target='not-approved')
    assert grant.uses_consumed == 0


def test_rolling_back_cost_counter_cannot_restore_budget(authority):
    ledger,service,_=authority
    grant=mint(authority,uses=3,max_cost=10.0)
    consume(service,grant,cost=6.0)
    with sqlite3.connect(ledger.path+'.authority.sqlite3') as db:
        db.execute("UPDATE grants SET spent='0' WHERE id=?",(grant.id,))
    with pytest.raises(CapabilityError,match='consumption_state_unverifiable'):
        consume(service,grant,cost=6.0)
    assert grant.uses_consumed == 1


def test_revocation_receipt_blocks_state_rollback(authority):
    ledger,service,_=authority
    grant=mint(authority)
    with get_db_session() as session: service.revoke(session,grant.id,reason='stop')
    grant.revocation_status,grant.status='active','active'
    with sqlite3.connect(ledger.path+'.authority.sqlite3') as db:
        db.execute("UPDATE grants SET status='active' WHERE id=?",(grant.id,))
    with pytest.raises(CapabilityError,match='revoked'): consume(service,grant)


def test_safety_changed_while_waiting_for_authority_lock_blocks_consumption(authority, monkeypatch):
    import threading
    import runner
    from services.authority_state import authority_transaction
    ledger, service, _ = authority
    grant = mint(authority)
    first_check = threading.Event()
    paused = {"value": False}
    def read_crisis():
        first_check.set()
        return paused["value"]
    monkeypatch.setattr(runner.crisis_service, "is_paused", read_crisis)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with authority_transaction(ledger.path):
            pending = pool.submit(consume, service, grant)
            assert first_check.wait(2)
            paused["value"] = True
        with pytest.raises(CapabilityError, match="crisis_paused"):
            pending.result(timeout=5)
    assert grant.uses_consumed == 0
    assert ledger.replay("capability_consumed") == []


@pytest.mark.parametrize("malformed", ["false", "true", 1, [], None])
def test_malformed_live_value_is_never_authority(authority, monkeypatch, malformed):
    _, service, _ = authority
    grant = mint(authority)
    monkeypatch.setattr(get_config(), "LIVE", malformed)
    with pytest.raises(CapabilityError, match="disarmed"):
        consume(service, grant)
    assert grant.uses_consumed == 0
