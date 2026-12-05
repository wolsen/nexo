import unittest
from lab_fabric.wireguard import render
from lab_fabric.plan import compile_topology
import yaml
from pathlib import Path

class WireGuardTests(unittest.TestCase):
    def setUp(self):
        self.top=yaml.safe_load(Path('examples/reserved-remote-access.yaml').read_text())
        self.plan=compile_topology(self.top)
    def render(self):return render(self.top,self.plan,'A'*43+'=','B'*43+'=')
    def test_routes_are_scoped_and_no_default_route(self):
        r=self.render()
        self.assertNotIn('0.0.0.0/0',r['workstation_config'])
        self.assertIn('10.231.100.0/24',r['workstation_config'])
        self.assertIn('ip saddr 10.231.254.2',r['nft'])
        self.assertIn('snat to 10.231.100.14',r['nft'])
        self.assertNotIn('flush ruleset',r['nft'])
    def test_rejects_overlap_and_unnumbered_gateway(self):
        self.top['remote_access']['cidr']='10.231.100.0/30'
        with self.assertRaisesRegex(ValueError,'overlaps'):self.render()
        self.top['remote_access']['cidr']='10.231.254.0/30'
        self.plan['hosts']['gadomski']['networks']['external']['address']=None
        with self.assertRaisesRegex(ValueError,'numbered'):self.render()
    def test_rejects_config_injection_in_mtu(self):
        self.top['remote_access']['mtu']='1380\nPostUp = bad'
        with self.assertRaisesRegex(ValueError,'MTU'):self.render()

    def test_wireguard_requires_explicit_opt_in(self):
        del self.top['remote_access']['enabled']
        with self.assertRaisesRegex(ValueError,'optional'):self.render()
        self.top['remote_access']['enabled']=False
        with self.assertRaisesRegex(ValueError,'optional'):self.render()
        self.top['remote_access']['enabled']=True
        self.assertEqual(self.render()['gateway'],'gadomski')
