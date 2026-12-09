import json
import unittest
from research_flow.model import ModelClient,ModelError,ChatModelClient,CodexClient


class ModelTests(unittest.TestCase):
    def test_request_uses_text_model_fresh_context_and_no_secret_in_public_config(self):
        client=ModelClient.from_env({'ANTHROPIC_BASE_URL':'https://example.com/v1',
            'ANTHROPIC_AUTH_TOKEN':'secret-for-test','ANTHROPIC_MODEL':'image-model',
            'ANTHROPIC_DEFAULT_SONNET_MODEL':'text-pro'})
        request=client.request('研究员','只返回JSON',max_tokens=100)
        payload=json.loads(request.data)
        self.assertEqual(payload['model'],'text-pro')
        self.assertEqual(len(payload['messages']),1)
        self.assertEqual(request.full_url,'https://example.com/v1/messages')
        self.assertNotIn('secret-for-test',json.dumps(client.public_config()))

    def test_response_must_contain_text_and_not_truncated(self):
        client=ModelClient('https://example.com/v1','secret','text-pro')
        self.assertEqual(client.parse({'content':[{'type':'text','text':'{"ok":true}'}],'stop_reason':'end_turn'}),' {"ok":true}'.strip())
        with self.assertRaises(ModelError):client.parse({'content':[]})
        with self.assertRaises(ModelError):client.parse({'content':[{'type':'text','text':'partial'}],'stop_reason':'max_tokens'})

    def test_missing_or_insecure_config_rejected(self):
        with self.assertRaises(ModelError):ModelClient.from_env({})
        with self.assertRaises(ModelError):ModelClient('http://example.com/v1','secret','text-pro')

    def test_chat_protocol_uses_fresh_system_and_user_messages(self):
        client=ChatModelClient('https://coding.dashscope.aliyuncs.com/v1','secret','qwen3.5-plus')
        req=client.request('researcher','proposal',100)
        body=json.loads(req.data)
        self.assertEqual(req.full_url,'https://coding.dashscope.aliyuncs.com/v1/chat/completions')
        self.assertEqual([m['role'] for m in body['messages']],['system','user'])
        self.assertFalse(body['enable_thinking'])
        self.assertEqual(client.parse({'choices':[{'message':{'content':'OK'},'finish_reason':'stop'}]}),'OK')
        with self.assertRaises(ModelError):
            client.parse({'choices':[{'message':{'content':'partial'},'finish_reason':'length'}]})

    def test_codex_command_is_ephemeral_readonly_and_preserves_user_rules(self):
        from pathlib import Path
        client=CodexClient(Path('/tmp/flow-context'))
        command=client.command(Path('/tmp/result.json'))
        self.assertIn('--ephemeral',command)
        self.assertIn('read-only',command)
        self.assertIn('--ignore-user-config',command)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',command)
        self.assertNotIn('--ignore-rules',command)
        self.assertEqual(client.parse_text('```json\n{"ok": true}\n```'),{'ok':True})
        with self.assertRaises(ModelError):client.parse_text('not-json')

    def test_codex_timeout_kills_its_descendant_processes(self):
        import tempfile,time,sys
        from pathlib import Path
        root=Path(tempfile.mkdtemp(prefix='worker-timeout-'))
        marker=root/'child-done.txt'
        child="import time;from pathlib import Path;time.sleep(0.7);Path("+repr(str(marker))+").write_text('orphan')"
        parent="import subprocess,time,sys;subprocess.Popen([sys.executable,'-c',"+repr(child)+"]);time.sleep(5)"
        client=CodexClient(root,timeout=.15)
        client.command=lambda output:[sys.executable,'-c',parent]
        with self.assertRaises(ModelError):client.complete('test','test')
        time.sleep(.8)
        self.assertFalse(marker.exists())

class DiagnosticTests(unittest.TestCase):
    def test_failure_categories_never_echo_remote_secrets(self):
        for body,code in [('connection reset by peer secret-token','MODEL_NETWORK'),('usage_limit_reached Bearer secret-token','MODEL_QUOTA'),('401 unauthorized secret-token','MODEL_AUTH'),('unrecognized failure secret-token','MODEL_WORKER_EXIT')]:
            error=CodexClient.failure(1,'',body)
            self.assertEqual(error.code,code);self.assertNotIn('secret-token',str(error));self.assertTrue(error.retryable)
    def test_invalid_output_is_not_transport_error(self):
        from pathlib import Path
        with self.assertRaises(ModelError) as ctx:CodexClient(Path('/tmp/flow-context')).parse_text('broken')
        self.assertEqual(ctx.exception.code,'MODEL_OUTPUT');self.assertFalse(ctx.exception.retryable)

if __name__=='__main__':unittest.main()

class RuntimeDirectoryTests(unittest.TestCase):
 def test_worker_recreates_missing_runtime_directory_before_launch(self):
  import tempfile,sys
  from pathlib import Path
  root=Path(tempfile.mkdtemp(prefix='worker-runtime-test-'));client=CodexClient(root)
  client.workdir=root/'new-runtime-not-yet-present'
  def command(output):
   script='import os;from pathlib import Path;os.chdir('+repr(str(client.workdir))+');Path('+repr(str(output))+').write_text(\'{"ok":true}\')'
   return [sys.executable,'-c',script]
  client.command=command
  self.assertEqual(client.complete('test','test')['data'],{'ok':True})
