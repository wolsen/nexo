import unittest
from lab_fabric.agent import network_drift


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.network = dict(type='vxlan', vni=100, vxlan='vx', interface='br',
                            mtu=1450, address='10.0.0.2', cidr='10.0.0.0/24', peers=['192.0.2.2'])
        self.plan = dict(underlay_address='192.0.2.1', networks={'management':self.network})
        self.links = {'vx':dict(mtu=1450, linkinfo=dict(info_kind='vxlan',
                        info_data=dict(id=100,local='192.0.2.1',port=4789))), 'br':dict(mtu=1450)}
        self.addresses = [dict(ifname='br',addr_info=[dict(local='10.0.0.2',prefixlen=24,scope='global')])]
        self.fdb = [dict(ifname='vx',dst='192.0.2.2',mac='00:00:00:00:00:00')]

    def check(self):
        return network_drift(self.plan,self.links,self.addresses,self.fdb)

    def test_matching_runtime(self):
        self.assertEqual(self.check(),[])

    def test_wrong_vni_endpoint_and_tunnel_mtu(self):
        self.links['vx']['linkinfo']['info_data'].update(id=101,local='192.0.2.9')
        self.links['vx']['mtu']=1500
        self.assertEqual(set(self.check()),{'VNI/type vx','VTEP endpoint vx','MTU vx'})

    def test_wrong_prefix_and_missing_replication_peer(self):
        self.addresses[0]['addr_info'][0]['prefixlen']=32
        self.fdb=[]
        self.assertEqual(set(self.check()),{'address br','FDB vx -> 192.0.2.2'})

    def test_unnumbered_handoff_rejects_global_address(self):
        self.network['address']=None
        self.assertEqual(self.check(),['unexpected address br'])
        self.addresses[0]['addr_info']=[]
        self.assertEqual(self.check(),[])

    def test_rejects_unexpected_flood_destination(self):
        self.fdb.append(dict(ifname='vx',dst='192.0.2.99',mac='00:00:00:00:00:00'))
        self.assertEqual(self.check(),['unexpected FDB vx -> 192.0.2.99'])
