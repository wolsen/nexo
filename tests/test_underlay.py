import unittest
from lab_fabric.underlay import assess


def nic(name, speed, address, *, carrier=True, route=None):
    return {'interface':name,'speed_mbps':speed,'carrier':carrier,
            'addresses':[{'address':address,'peer_routes':{
                '192.0.2.2':{'interface':route or name}}}]}


class UnderlayTests(unittest.TestCase):
    def test_prefers_negotiated_ten_gigabit_path(self):
        result = assess([nic('slow',1000,'192.0.2.1'),
                         nic('fast',10000,'198.51.100.1')], '192.0.2.1',['192.0.2.2'])
        self.assertEqual(result['recommended_address'],'198.51.100.1')
        self.assertFalse(result['selected']['meets_preference'])

    def test_does_not_recommend_down_or_unrouted_fast_port(self):
        result = assess([nic('slow',1000,'192.0.2.1'),
                         nic('down',100000,'198.51.100.1',carrier=False),
                         nic('wrong-route',25000,'198.51.100.2',route='slow')],
                        '192.0.2.1',['192.0.2.2'])
        self.assertEqual(result['recommended_address'],'192.0.2.1')

    def test_unknown_speed_is_not_assumed_fast(self):
        result = assess([nic('unknown',None,'192.0.2.1')], '192.0.2.1',['192.0.2.2'])
        self.assertIsNone(result['recommended_address'])
        self.assertTrue(result['warnings'])

    def test_all_peer_routes_must_use_candidate(self):
        result = assess([nic('fast',10000,'192.0.2.1')],
                        '192.0.2.1',['192.0.2.2','192.0.2.3'])
        self.assertIsNone(result['recommended_address'])

    def test_threshold_is_configurable_and_not_a_hard_failure(self):
        result = assess([nic('ten',10000,'192.0.2.1')],
                        '192.0.2.1',['192.0.2.2'],25000)
        self.assertEqual(result['recommended_address'],'192.0.2.1')
        self.assertFalse(result['selected']['meets_preference'])

    def test_preserves_existing_address_for_equal_speed(self):
        result = assess([nic('a',10000,'198.51.100.1'),nic('b',10000,'192.0.2.1')],
                        '192.0.2.1',['192.0.2.2'])
        self.assertEqual(result['recommended_address'],'192.0.2.1')
