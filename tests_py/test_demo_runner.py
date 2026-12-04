"""Local runner must be explicitly limited to loopback and avoid production secrets."""
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from backend.local_demo import _demo_cookie_secret, make_demo_env, require_loopback
from backend.service import make_app
from backend.store import GameStore


@pytest.fixture(autouse=True)
def isolate_demo_environment():
    with patch.dict(os.environ):
        for key in ('TDM_COOKIE_SECRET','TDM_ADMIN_KEY','TDM_DEMO_MODE',
                    'TDM_PUBLISH_IMAGES','TDM_COOKIE_SECURE'):
            os.environ.pop(key,None)
        yield


def test_demo_runner_rejects_public_host():
    with pytest.raises(ValueError): require_loopback('0.0.0.0')
    with pytest.raises(ValueError): require_loopback('192.168.1.10')
    assert require_loopback('127.0.0.1')=='127.0.0.1'

def test_local_runner_sets_procedural_mode(tmp_path):
    state=tmp_path/'demo-state'
    make_demo_env(state)
    assert len(os.environ['TDM_COOKIE_SECRET'])==64
    assert os.environ['TDM_DEMO_MODE']=='true'
    assert os.environ['TDM_PUBLISH_IMAGES']=='false'
    assert stat.S_IMODE((state/'.tdm-demo-session-secret').stat().st_mode)==0o600
    assert stat.S_IMODE(state.stat().st_mode)==0o700


def test_restart_keeps_existing_browser_ballot_and_forecast(tmp_path):
    state=tmp_path/'same-demo'
    make_demo_env(state)
    store=GameStore(state/'votes.sqlite3')
    store.initialize()
    store.bootstrap_samples([(i,i%10) for i in range(20)],'identity-test')
    store.open_round('round-0001','initial',(3,5),123)
    with TestClient(make_app(store,state)) as client:
        client.get('/v1/rounds/current')
        assert client.put('/v1/rounds/round-0001/picks/4').status_code==200
        assert client.put('/v1/rounds/round-0001/note',json={'text':'restart test'}).status_code==200
        assert client.put('/v1/rounds/round-0001/forecast/me',json={'probability_pct':65}).status_code==200
        cookie=client.cookies.get('tdm_session')

    make_demo_env(state)
    reopened=GameStore(state/'votes.sqlite3')
    reopened.initialize()
    with TestClient(make_app(reopened,state)) as restarted:
        restarted.cookies.set('tdm_session',cookie)
        ballot=restarted.get('/v1/rounds/round-0001/picks/me')
        assert ballot.json()['ids']==[4]
        assert ballot.json()['note']=='restart test'
        assert restarted.get('/v1/rounds/round-0001/forecast/me').json()['probability_pct']==65
        assert 'set-cookie' not in ballot.headers

    other=tmp_path/'another-demo'
    make_demo_env(other)
    # Even against the same stored ballots, another demo's key must not
    # recognize a cookie issued by this demo.
    with TestClient(make_app(reopened,other)) as different_demo:
        different_demo.cookies.set('tdm_session',cookie)
        ballot=different_demo.get('/v1/rounds/round-0001/picks/me')
        assert ballot.json()['ids']==[]
        assert 'set-cookie' in ballot.headers


@pytest.mark.parametrize('invalid',['short','g'*64,'a'*64+'\n\nextra'])
def test_invalid_persisted_secret_fails_without_rotating(tmp_path,invalid):
    key=tmp_path/'.tdm-demo-session-secret'
    key.write_text(invalid)
    key.chmod(0o600)
    with pytest.raises(RuntimeError,match='Invalid local demo session key'):
        make_demo_env(tmp_path)
    assert key.read_text()==invalid
    assert 'TDM_COOKIE_SECRET' not in os.environ


def test_world_readable_secret_is_rejected(tmp_path):
    key=tmp_path/'.tdm-demo-session-secret'
    key.write_text('a'*64+'\n')
    key.chmod(0o644)
    with pytest.raises(RuntimeError,match='mode 0600'):
        make_demo_env(tmp_path)


def test_concurrent_first_launches_share_one_complete_secret(tmp_path):
    state=tmp_path/'simultaneous'
    with ThreadPoolExecutor(max_workers=6) as pool:
        keys=list(pool.map(lambda _: _demo_cookie_secret(state),range(12)))
    assert len(set(keys))==1
    assert len(keys[0])==64
    assert sorted(path.name for path in state.iterdir())==['.tdm-demo-session-secret']
