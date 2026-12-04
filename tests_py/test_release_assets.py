"""Exercise the browser dependency graph from the files copied into the image.

This stages Docker COPY inputs; it does not build or start a Docker container.
The real API routes then serve the staged files so a missing CSS/module fails
even when it remains available in the source checkout.
"""
from html.parser import HTMLParser
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit

from fastapi.testclient import TestClient
from backend import service
from backend.store import GameStore


ROOT = Path(__file__).resolve().parents[1]


class BrowserResources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.resources = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'link' and attrs.get('rel') == 'stylesheet':
            self.resources.append((attrs['href'], 'text/css'))
        elif tag == 'script' and attrs.get('src'):
            self.resources.append((attrs['src'], 'javascript'))


def stage_docker_copy_inputs(destination):
    """Mirror the repository's plain COPY declarations without invoking Docker."""
    for line in (ROOT / 'Dockerfile').read_text().splitlines():
        if not line.startswith('COPY '):
            continue
        *sources, target = shlex.split(line.removeprefix('COPY '))
        target_path = destination / target.removeprefix('./')
        for source in sources:
            source_path = ROOT / source
            if source_path.is_dir():
                shutil.copytree(source_path, target_path, dirs_exist_ok=True)
            else:
                target_path.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_path, target_path / source_path.name)


class ReleaseAssetsTest(unittest.TestCase):
    def test_live_and_demo_dependencies_are_served_from_packaged_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            packaged = root / 'app'
            packaged.mkdir()
            stage_docker_copy_inputs(packaged)
            store = GameStore(root / 'votes.sqlite3')
            store.initialize()
            with patch.dict('os.environ', {'TDM_COOKIE_SECRET': 'release-test-' * 6}), \
                    patch.object(service, '__file__', str(packaged / 'backend/service.py')):
                with TestClient(service.make_app(store, root)) as client:
                    for page in ('/', '/live.html', '/demo.html'):
                        with self.subTest(page=page):
                            response = client.get(page)
                            self.assertEqual(response.status_code, 200)
                            parser = BrowserResources()
                            parser.feed(response.text)
                            self.assertGreater(len(parser.resources), 0)
                            pending = [(urljoin(page, url), mime) for url, mime in parser.resources]
                            visited = set()
                            while pending:
                                url, mime = pending.pop()
                                if url in visited or urlsplit(url).netloc:
                                    continue
                                visited.add(url)
                                asset = client.get(url)
                                self.assertEqual(asset.status_code, 200, url)
                                self.assertIn(mime, asset.headers.get('content-type', ''), url)
                                self.assertGreater(len(asset.content), 0, url)
                                if mime == 'javascript':
                                    imports = re.findall(
                                        r"(?:import|export)\s+[^;]*?\sfrom\s*['\"]([^'\"]+)['\"]",
                                        asset.text,
                                    )
                                    pending.extend((urljoin(url, imported), 'javascript') for imported in imports)


if __name__ == '__main__':
    unittest.main()
