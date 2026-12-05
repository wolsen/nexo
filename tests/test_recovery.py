import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from lab_fabric.agent import rollback, remove_obsolete_fdb


class RecoveryTests(unittest.TestCase):
    def test_rollback_restores_previous_files_and_deletes_only_recorded_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            previous, added, unrelated = root/'previous', root/'added', root/'unrelated'
            previous.write_text('new')
            added.write_text('new')
            unrelated.write_text('keep')
            (root/'pending.json').write_text(json.dumps({'token':'transaction',
                'backup':{str(previous):'old',str(added):None},
                'created':['lfv123456789'],'existing':['lfb987654321']}))
            with patch('lab_fabric.agent.run') as run, patch('lab_fabric.agent.generate'):
                rollback(root,'transaction')
            self.assertEqual(previous.read_text(),'old')
            self.assertFalse(added.exists())
            self.assertEqual(unrelated.read_text(),'keep')
            self.assertFalse((root/'pending.json').exists())
            deletions = [c.args for c in run.call_args_list if c.args[:3] == ('ip','link','del')]
            self.assertEqual(deletions,[('ip','link','del','dev','lfv123456789')])

    def test_stale_transaction_cannot_roll_back_new_transaction(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'pending.json').write_text(json.dumps({'token':'new'}))
            with patch('lab_fabric.agent.run') as run:
                with self.assertRaisesRegex(RuntimeError,'token mismatch'):
                    rollback(root,'old')
            run.assert_not_called()

    def test_fdb_removal_is_limited_to_recorded_old_peers(self):
        from types import SimpleNamespace
        old={'networks':{'m':{'type':'vxlan','vxlan':'lfv123456789','peers':['192.0.2.1','192.0.2.2']}}}
        new={'networks':{'m':{'type':'vxlan','vxlan':'lfv123456789','peers':['192.0.2.2']}}}
        rows=[{'ifname':'lfv123456789','dst':ip,'mac':'00:00:00:00:00:00'} for ip in ['192.0.2.1','192.0.2.2','192.0.2.99']]
        with patch('lab_fabric.agent.run',return_value=SimpleNamespace(stdout=json.dumps(rows))) as run:
            remove_obsolete_fdb(old,new)
        self.assertEqual([c.args for c in run.call_args_list if c.args[:3]==('bridge','fdb','del')],
            [('bridge','fdb','del','00:00:00:00:00:00','dev','lfv123456789','dst','192.0.2.1','self')])
