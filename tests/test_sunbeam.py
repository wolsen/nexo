from pathlib import Path
import unittest
import yaml
from lab_fabric.plan import compile_topology
from lab_fabric.sunbeam import render

class SunbeamInputsTests(unittest.TestCase):
    def setUp(self):self.top=yaml.safe_load(Path('examples/sunbeam-baseline.yaml').read_text())
    def render(self):return render(self.top,compile_topology(self.top))
    def test_native_storage_and_data_with_overlay_provider_mtu(self):
        m=self.render();charms=m['core']['software']['charms']
        self.assertEqual(charms['neutron-k8s']['config']['physical-network-mtus'],'physnet1:1450')
        self.assertFalse(charms['openstack-hypervisor']['config']['use-data-binding'])
        self.assertIn('10.241.56.0/21',charms['microceph']['config']['ceph-cluster-network'])
        self.assertNotIn('10.241.22.0/24',charms['microceph']['config']['ceph-cluster-network'])
    def test_rejects_numbered_product_handoff(self):
        self.top['networks']['external']['unnumbered']=[]
        with self.assertRaisesRegex(ValueError,'unnumbered'):self.render()
    def test_rejects_vip_collision(self):
        self.top['sunbeam']['vip_range']='10.231.100.11-10.231.100.15'
        with self.assertRaisesRegex(ValueError,'overlaps'):self.render()
    def test_requires_explicit_discovered_hostnames(self):
        self.top['sunbeam']['hostnames']={}
        with self.assertRaisesRegex(ValueError,'hostnames'):self.render()
