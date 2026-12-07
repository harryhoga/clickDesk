"""在临时仓库中推送到本地裸仓库，以模拟接口代替 GitHub。"""
from contextlib import ExitStack
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

loader = SourceFileLoader('clickdeck_release', str(Path(__file__).resolve().parents[1] / 'scripts/release'))
release = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(release)


class FakeGitHub(release.GitHub):
    """运行真实命令组装逻辑，仅替换 gh 子进程。"""
    def __init__(self):
        self.repo = 'test/project'
        self.row = None
        self.corrupt = False
        self.interrupt = False
        self.calls = []

    def cli(self, *args, **kw):
        self.calls.append(args)
        if args[:4] == ('gh', 'api', '--hostname', 'github.com'):
            if args[4] == 'repos/test/project/releases?per_page=100&page=1':
                return json.dumps([self.row] if self.row else [])
            if args[4:] == ('repos/test/project/releases/assets/2', '--method', 'DELETE'):
                self.row['assets'] = []
                return ''
        if args[:2] != ('gh', 'release') or args[-2:] != ('--repo', 'github.com/test/project'):
            raise AssertionError(args)
        command, tag = args[2:4]
        options = args[4:-2]
        if command == 'create':
            assert options[:3] == ('--verify-tag', '--draft', '--target')
            assert options[4:] == ('--title', '咔嗒 1.2.3', '--notes-file', '-')
            self.row = dict(tag_name=tag, body=kw['input'], id=1, draft=True,
                            html_url='测试仓库', assets=[])
        elif command == 'upload' and len(options) == 1:
            if self.interrupt:
                raise ConnectionError('模拟网络中断')
            file = Path(options[0])
            content = file.read_bytes()
            self.row['assets'].append(dict(id=2, name=file.name, size=len(content), state='uploaded',
                digest='sha256:' + ('错误校验值' if self.corrupt else hashlib.sha256(content).hexdigest())))
        elif command == 'edit' and options == ('--draft=false', '--latest'):
            self.row['draft'] = False
        else:
            raise AssertionError(args)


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
        original_run = release.run
        stack.enter_context(patch.object(release, 'run', side_effect=lambda cmd, *args, **kw:
            (self.api.cli if cmd == 'gh' else original_run)(cmd, *args, **kw)))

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

    def test_release_notes_include_only_explicit_user_changes(self):
        def commit(subject, *notes):
            self.go('commit', '--allow-empty', '-qm', subject, '-m', '\n'.join(notes))
        commit('旧版本提交', 'Release-Note: 修复：已发布的修复')
        self.go('tag', 'v1.2.2')
        commit('内部调整', 'Signed-off-by: Example <test@example.invalid>')
        commit('底层实现细节', 'Release-Note: 修复：恢复设备连接后可以继续听写。',
               'Release-Note: 功能：设备页显示配对提示。')
        commit('打包细节', 'Release-Note: 安装：升级时会保留原有配置。',
               'Release-Note: 功能：设备页显示配对提示。')
        self.head = release.clean_head()
        expected = ('## 功能\n\n- 设备页显示配对提示。\n\n## 修复\n\n- 恢复设备连接后可以继续听写。'
                    '\n\n## 安装\n\n- 升级时会保留原有配置。\n\n')
        self.assertEqual(release.release_notes('v1.2.3', self.head), expected)
        self.publish()
        self.assertTrue(self.api.row['body'].startswith(expected))
        self.assertNotIn('底层实现细节', self.api.row['body'])

    def test_maintenance_only_keeps_download_instructions(self):
        self.assertEqual(release.release_notes('v1.2.3', self.head), '')
        self.publish()
        body = self.api.row['body']
        self.assertIn('clickdeck_1.2.3_amd64.deb', body)
        self.assertIn('SHA-256', body)
        self.assertNotIn('用于验证的提交', body)
        self.assertNotIn('本版更新', body)

    def test_unknown_category_does_not_leak_into_notes(self):
        self.go('commit', '--allow-empty', '-qm', '更新', '-m', 'Release-Note: 其他：更新')
        self.head = release.clean_head()
        with patch('sys.stderr') as warning:
            self.assertEqual(release.release_notes('v1.2.3', self.head), '')
        self.assertTrue(warning.write.called)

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

    def test_incomplete_asset_retry(self):
        self.api.interrupt = True
        with self.assertRaises(ConnectionError):
            self.publish()
        self.api.row['assets'] = [dict(id=2, name='clickdeck_1.2.3_amd64.deb', state='starter', size=0)]
        self.api.interrupt = False
        self.publish()
        self.assertFalse(self.api.row['draft'])
        self.assertEqual(len(self.api.row['assets']), 1)

    def test_missing_cli_or_login(self):
        with patch.object(release.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'sudo apt install gh'):
                release.GitHub('test/project')
        with patch.object(release.shutil, 'which', return_value='/usr/bin/gh'), patch.object(
                subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)) as gh:
            with self.assertRaisesRegex(ValueError, 'gh auth login'):
                release.GitHub('test/project')
            self.assertEqual(gh.call_args.args[0], ['gh', 'auth', 'status', '--hostname', 'github.com'])
