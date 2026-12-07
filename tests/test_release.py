"""在临时仓库中推送到本地裸仓库，以模拟接口代替 GitHub。"""
from contextlib import ExitStack
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

loader = SourceFileLoader('clickdeck_release', str(Path(__file__).resolve().parents[1] / 'scripts/release'))
release = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(release)


class FakeGitHub:
    def __init__(self):
        self.row = None
        self.corrupt = False
        self.interrupt = False

    def find(self, tag):
        return self.row

    def api(self, method, path='', **kw):
        if method == 'POST' and not path:
            self.row = dict(kw['json'], id=1, upload_url='https://uploads.github.com/test',
                            html_url='测试仓库', assets=[])
            return self.row
        if method == 'POST':
            if self.interrupt:
                raise ConnectionError('模拟网络中断')
            content = kw['data'].read()
            asset = dict(id=2, name=kw['params']['name'], size=len(content), state='uploaded',
                         digest='sha256:' + ('错误校验值' if self.corrupt else hashlib.sha256(content).hexdigest()))
            self.row['assets'].append(asset)
            return asset
        if method == 'PATCH' and path == '/1':
            self.row.update(kw['json'])
            return self.row
        raise AssertionError((method, path))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = tmp / 'work'
        self.origin = tmp / 'origin.git'
        for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
            if k in os.environ:
                self.skipTest('需要独立的 Git 工作区')
        self.go('init', '--quiet', '--bare', self.origin)
        self.go('init', '--quiet', '-b', 'main', self.root)
        stack.callback(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.go('config', 'user.name', '发布测试')
        self.go('config', 'user.email', 'test@example.invalid')
        self.go('config', 'commit.gpgsign', 'false')
        self.go('config', 'tag.gpgsign', 'false')
        Path('.gitignore').write_text('/dist/\n')
        self.go('add', '.gitignore')
        self.go('commit', '-qm', '用于验证的提交')
        self.go('remote', 'add', 'origin', self.origin)
        stack.enter_context(patch.object(release, 'ROOT', self.root))
        self.builder = stack.enter_context(patch.object(release, 'build', side_effect=self.build))
        self.head = release.clean_head()
        self.api = FakeGitHub()

    @staticmethod
    def go(*args):
        return subprocess.check_output(['git', *args], text=True).strip()

    @staticmethod
    def build(version, arch, out):
        out.mkdir(exist_ok=True)
        pkg = out / f'clickdeck_{version}_{arch}.deb'
        pkg.write_bytes(b'package')
        return pkg

    def publish(self):
        release.publish('1.2.3', self.api, self.head, 'amd64')

    def test_retry_after_upload_failure(self):
        self.api.interrupt = True
        with self.assertRaises(ConnectionError):
            self.publish()
        self.assertTrue(self.api.row['draft'])
        self.assertEqual(self.go('--git-dir', self.origin, 'rev-parse', 'v1.2.3^{}'), self.head)
        self.api.interrupt = False
        self.publish()
        self.publish()
        self.assertFalse(self.api.row['draft'])
        self.assertEqual(len(self.api.row['assets']), 1)
        self.assertEqual(self.builder.call_count, 1)

    def test_build_failure_creates_no_tag(self):
        self.builder.side_effect = ValueError('测试失败')
        with self.assertRaisesRegex(ValueError, '测试失败'):
            self.publish()
        self.assertFalse(self.go('tag', '-l'))
        self.assertFalse(self.go('ls-remote', 'origin'))
        self.assertIsNone(self.api.row)

    def test_bad_digest_never_published(self):
        self.api.corrupt = True
        with self.assertRaisesRegex(ValueError, '校验值不符'):
            self.publish()
        with self.assertRaisesRegex(ValueError, '校验值不符'):
            self.publish()
        self.assertTrue(self.api.row['draft'])

    def test_existing_remote_tag_not_moved(self):
        self.go('tag', 'v1.2.3')
        self.go('push', '-q', 'origin', 'v1.2.3')
        self.go('commit', '--allow-empty', '-qm', '新提交')
        self.head = release.clean_head()
        with self.assertRaisesRegex(ValueError, '远端'):
            self.publish()
        self.builder.assert_not_called()

    def test_clean_head_rejects_dirty_tree(self):
        Path('未完成').touch()
        with self.assertRaisesRegex(ValueError, '收起'):
            release.clean_head()
