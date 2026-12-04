"""Real loopback HTTP acceptance check with a wall-clock voting deadline.

Uses original synthetic data and real PyTorch updates. No browser, public
network, administrator early lock, or direct deadline modification is used.
"""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from backend.local_demo import make_demo_env
from backend.ml import prepare_demo
from backend.service import make_app
from backend.store import GameStore
from backend.worker import poll_once


def main():
    import socket
    with tempfile.TemporaryDirectory(prefix='tdm-timed-release-') as temporary:
        state = Path(temporary)
        make_demo_env(state)
        os.environ['TDM_ROUND_SECONDS'] = '15'
        prepare_demo(state)
        store = GameStore(state / 'votes.sqlite3')
        store.initialize()
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(make_app(store, state), log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started, 'HTTP server did not start'
            base = f'http://127.0.0.1:{port}'
            with httpx.Client(base_url=base, trust_env=False, timeout=15) as alice, \
                    httpx.Client(base_url=base, trust_env=False, timeout=15) as bob:
                current = alice.get('/v1/rounds/current').json()
                round_id = current['round']['id']
                samples = alice.get('/v1/samples?limit=2').json()['items']
                sample_id = samples[0]['id']
                for path in ('/', '/live.html', '/styles.css', '/live.css', '/game.css',
                             '/experience.css', '/live.js', '/src/game-view.js'):
                    assert alice.get(path).status_code == 200, path
                image = alice.get(samples[0]['image_url'])
                assert image.status_code == 200 and image.headers['content-type'].startswith('image/png')
                ballot = f'/v1/rounds/{round_id}'
                assert alice.put(f'{ballot}/picks/{sample_id}').status_code == 200
                assert bob.put(f'{ballot}/picks/{sample_id}').status_code == 200
                assert alice.put(f'{ballot}/note', json={'text': '輪郭の違いを手掛かりに推薦'}).status_code == 200
                assert alice.put(f'{ballot}/forecast/me', json={'probability_pct': 75}).status_code == 200
                summary = alice.get('/v1/rounds/current').json()['vote_summary']
                assert summary['vote_count'] == summary['voter_count'] == 2
                assert poll_once(store, Path('.'), state, 15) == 'OPEN'
                print('PASS: HTTP assets, images, two sessions, votes, note, forecast; worker waits', flush=True)

                while time.time() < current['round']['closes_at'] + 0.05:
                    time.sleep(0.1)
                late = alice.put(f'{ballot}/picks/{samples[1]["id"]}')
                assert late.status_code == 409, late.text
                print('PASS: deadline rejects changes before worker closure', flush=True)
                poll_once(store, Path('.'), state, 15)
                result = alice.get(f'{ballot}/results').json()['results']
                assert result['community_steps'] == result['random_steps'] == 40
                following = alice.get('/v1/rounds/current').json()['round']
                assert following['id'] != round_id and following['status'] == 'OPEN'
                personal = alice.get(f'{ballot}/participation/me').json()
                assert personal['recommended_count'] == personal['adopted_count'] == 1
                evidence = {
                    'transport': 'real loopback HTTP to Uvicorn; no browser',
                    'dataset': 'SYNTHETIC_PIXEL_ART', 'round': round_id,
                    'next_round': following['id'], 'round_seconds': 15,
                    'vote_count': 2, 'voter_count': 2, 'community_steps': 40,
                    'random_steps': 40, 'late_vote_http_status': 409,
                    'personal_adopted_count': 1, 'promotion': result['promotion'],
                    'forecast_saved': True,
                }
                output = Path(os.getenv('TDM_ARTIFACT_DIR', 'artifacts/release'))
                output.mkdir(parents=True, exist_ok=True)
                (output / 'timed-http.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
                print(json.dumps(evidence, ensure_ascii=False), flush=True)
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            sock.close()


if __name__ == '__main__':
    main()
