"""Socket-free recovery regression tests; no real cluster resources are touched."""
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "paas" / "tests")]
import failover
import paas_recovery as pr
from controller import App, Paas, Error
from test_paas import FakeCaas
import router


class ManagedRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeCaas()
        self.paas = Paas(self.api)
        self.app = App('notes', 'example/notes:v1', 2)
        self.paas.apply(self.app)
        self.recovery = pr.RecoveryPaas.__new__(pr.RecoveryPaas)
        self.recovery.api = self.api
        self.recovery.hosts = self.paas.hosts

    def lose(self, host):
        lost = [c for c in self.api.containers.values() if c['host'] == host]
        self.api.hosts = [h for h in self.api.hosts if h['name'] != host]
        for c in lost:
            del self.api.containers[c['name']]
            self.api.configs.pop(c['name'], None)
            self.api.revisions.pop(c['name'], None)
        # FakeCaas names new hosts by count; use a distinct survivor name.
        if self.api.hosts and self.api.hosts[0]['name'] == 'vm-2':
            self.api.hosts[0].update(name='vm-3', physical_host_id=3)
            for c in self.api.containers.values():
                if c['host'] == 'vm-2':
                    c['host'] = 'vm-3'
        return lost

    def test_lost_replica_surviving_router(self):
        inventory = list(self.api.containers.values())
        lost = [c for c in inventory if c['host'] == 'vm-2']
        plan, = pr.plan_apps(inventory, lost, self.paas)
        self.lose('vm-2')
        survivor = self.api.containers[self.app.names()[0]]
        self.recovery.recover_app(App(**plan))
        self.assertIs(self.api.containers[survivor['name']], survivor)
        self.assertEqual(set(router.active_names(self.api.configs['paas-notes-router'])), set(self.app.names()))
        self.assertEqual(len({self.api.containers[n]['host'] for n in self.app.names()}), 2)

    def test_router_loss_adopts_surviving_replica(self):
        inventory = list(self.api.containers.values())
        lost = [c for c in inventory if c['host'] == 'vm-1']
        plan, = pr.plan_apps(inventory, lost, self.paas)
        self.lose('vm-1')
        survivor = self.api.containers[self.app.names()[1]]
        self.recovery.recover_app(App(**plan))
        self.assertIs(self.api.containers[survivor['name']], survivor)
        self.assertEqual(set(router.active_names(self.api.configs['paas-notes-router'])), set(self.app.names()))

    def test_ambiguous_registry_is_not_guessed(self):
        inventory = list(self.api.containers.values())
        another = App('notes', 'example/notes:v2')
        inventory.append(dict(inventory[-1], name=another.names()[0], image=another.image))
        with self.assertRaisesRegex(Error, 'ambiguous'):
            pr.plan_apps(inventory, inventory, self.paas)

    def test_database_backup_guard_prevents_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            cfg = dict(state=state, tenants={}, portal='http://unused', vdc='unused')
            cloud = MagicMock()
            cloud.tenant.return_value = (MagicMock(), {})
            f = failover.Failover(cfg, cloud)
            db = dict(name='paasdb-notes', image='postgres:16-alpine', env={'POSTGRES_PASSWORD':'test'})
            guest = dict(name='ctr-a1', tenant='a', container_host=True, containers=[db], stacks=[])
            with self.assertRaisesRegex(Error, 'no matching PostgreSQL backup'):
                f.rebuild_tenant('a', [guest], f.policy('a'), state, MagicMock())
            cloud.caas_job.assert_not_called()
            cloud.delete_vm.assert_not_called()

    def test_backup_validation_and_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            db = dict(name='paasdb-notes', image='postgres:16-alpine', env={'POSTGRES_PASSWORD':'test'})
            raw = b'PGDMP test'
            path = pr.backup_path(state,'a',db['name'])
            pr.private_json(path, dict(fingerprint=pr.fingerprint(db), sha256=hashlib.sha256(raw).hexdigest(),
                                      archive=base64.b64encode(raw).decode(), created=1))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIsNotNone(pr.load_backup(state,'a',db))
            self.assertIsNone(pr.load_backup(state,'b',db))
            self.assertIsNone(pr.load_backup(state,'a',dict(db,env={'POSTGRES_PASSWORD':'changed'})))
            data = json.loads(path.read_text())
            data['sha256'] = 'bad'
            pr.private_json(path,data)
            self.assertIsNone(pr.load_backup(state,'a',db))

    def test_retry_keeps_original_snapshot_and_skips_completed_tenants(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            f = failover.Failover(dict(state=state, tenants={}), MagicMock())
            incident = dict(id='incident',node='hv201',started=1,down_since=1,victims=[{'tenant':'a'},{'tenant':'b'}],
                            actions=[], tenant_status={'a':'pending','b':'pending'},paas_plans={},checkpoints={})
            with patch.object(f,'rebuild_tenant',side_effect=[True, Error('temporary'), True]) as rebuild:
                f.resume(incident,state)
                self.assertEqual(incident['tenant_status'],{'a':'done','b':'pending'})
                saved = json.loads((state/'incident.json').read_text())
                f.resume(saved,state)
                self.assertEqual(saved['tenant_status'],{'a':'done','b':'done'})
                self.assertEqual([call.args[0] for call in rebuild.call_args_list],['a','b','b'])

    def test_failover_rebuilds_real_named_paas_without_hook(self):
        """Exercise Failover.step with a fake provider and the real PaaS controller."""
        api = FakeCaas()
        app = App('saas', 'example/notes:v1')
        Paas(api).apply(app)
        # Keep the fake scheduling independent of the host that was lost.
        placements = {'vm-1': 'hv201'}
        statuses = {'hub': 'Ready', 'hv201': 'NotReady', 'hv301': 'Ready', 'hv401': 'Ready'}
        cloud = MagicMock()
        cloud.nodes.side_effect = lambda: [dict(name=n, status=s, guests=sum(v == n for v in placements.values()))
                                           for n, s in statuses.items()]
        cloud.vms.side_effect = lambda: [dict(name=h, node=n, tenant='a', flavor='lab-container',
                                               image='dock-alpine-322', ip='10.0.0.10') for h,n in placements.items()]
        cloud.ports.return_value = []
        cloud.hosts.side_effect = lambda: [dict(h, tenant='a') for h in api.call('GET','/hosts')]
        cloud.containers.side_effect = lambda: [dict(c,tenant='a') for c in api.containers.values()]
        cloud.tenant.return_value = (MagicMock(), {'VDC_TOKEN':'fake'})
        def call(session, method, path, body=None, **kwargs):
            if path.endswith('/exec'):
                code, output = api.exec(path.split('/')[1],body['command'])
                return dict(exit_code=code,output=output)
            return api.call(method,path,body,missing=kwargs.get('missing',False))
        def job(session, method, path, body=None, **kwargs):
            if method == 'DELETE' and path.startswith('/hosts/'):
                host = path.split('/')[-1]
                api.hosts = [h for h in api.hosts if h['name'] != host]
                placements.pop(host)
            elif method == 'DELETE':
                name = path[1:]
                api.containers.pop(name,None)
                api.configs.pop(name,None)
                api.revisions.pop(name,None)
            else:
                api.job(method,path,body)
                if path == '/hosts':
                    h = api.hosts[-1]
                    h['spoke'] = 'hv301'
                    h['physical_host_id'] = 3
                    placements[h['name']] = 'hv301'
        cloud.caas.side_effect = call
        cloud.caas_job.side_effect = job
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            cfg=dict(state=state, tenants={}, portal='http://unused', grace=60, max_down_fraction=.5,
                     backup_interval=0, fence=True, vdc='unused')
            f=failover.Failover(cfg,cloud)
            with patch.object(failover,'now',return_value=100):
                f.step()
                self.assertEqual(placements['vm-1'],'hv201')
            with patch.object(failover,'now',return_value=161):
                f.step()
            iid=f.state['hv201']['evacuated']
            incident=json.loads((state/'incidents'/iid/'incident.json').read_text())
            self.assertEqual(incident['outcome'],'done')
            self.assertEqual(placements['vm-1'],'hv301')
            self.assertEqual(set(router.active_names(api.configs['paas-saas-router'])),set(app.names()))
            self.assertEqual(f.policy('a')['after'],())
            mutations=cloud.caas_job.call_count
            f.step()
            self.assertEqual(mutations,cloud.caas_job.call_count)

    def test_dump_roundtrip_through_chunked_exec(self):
        raw = b'PGDMP' + b'abc' * 20000
        digest = hashlib.sha256(raw).hexdigest()
        db = dict(name='paasdb-notes',image='postgres:16-alpine',env={'POSTGRES_PASSWORD':'test'})
        written=bytearray()
        def execute(name,command):
            if command[0]=='rm':
                return 0,''
            label=command[3] if len(command)>3 else ''
            if label=='backup':
                return 0,str(len(raw))
            if label=='read':
                offset=int(command[-1])*int(command[-2])
                return 0,base64.b64encode(raw[offset:offset+pr.CHUNK]).decode()
            if label=='hash':
                return 0,digest
            if label=='write':
                written.extend(base64.b64decode(command[-1]))
            return 0,''
        api=MagicMock()
        api.exec.side_effect=execute
        paas=MagicMock(api=api)
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            pr.backup(api,state,'a',db)
            saved=pr.load_backup(state,'a',db)
            self.assertIsNotNone(saved)
            pr.restore(paas,db,saved)
            self.assertEqual(bytes(written),raw)
            paas.create_storage.assert_called_once_with('notes')


if __name__ == '__main__':
    unittest.main()
