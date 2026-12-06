import argparse
import json
import sys
from pathlib import Path

import yaml

from .plan import PlanError, compile_topology
from . import remote, probe, validate, benchmark, latency, wireguard, sunbeam


def main():
    parser = argparse.ArgumentParser(prog='lab-fabric')
    sub = parser.add_subparsers(dest='operation', required=True)
    plan = sub.add_parser('plan', help='validate topology and render virtual-only configuration')
    plan.add_argument('topology', type=Path)
    plan.add_argument('--output', type=Path)
    for operation in ['discover', 'pmtu', 'validate', 'apply', 'status', 'destroy', 'wireguard-prepare', 'wireguard-apply', 'wireguard-status', 'wireguard-destroy', 'sunbeam-inputs']:
        action = sub.add_parser(operation)
        action.add_argument('topology', type=Path)
        action.add_argument('--output', type=Path)
        if operation in ('apply', 'destroy', 'status'):
            action.add_argument('--host', action='append', help='target only named hosts; may be repeated')
        if operation in ('apply', 'destroy'):
            action.add_argument('--dry-run', action='store_true')
    action = sub.add_parser('latency', help='sample ICMP RTT with randomized trial order')
    action.add_argument('topology', type=Path)
    action.add_argument('--source', required=True)
    action.add_argument('--target', required=True)
    action.add_argument('--networks', nargs='+', default=['underlay'])
    action.add_argument('--sizes', nargs='+', type=int, default=[56, 1200])
    action.add_argument('--count', type=int, default=1000)
    action.add_argument('--interval', type=float, default=.02)
    action.add_argument('--repeats', type=int, default=5)
    action.add_argument('--seed', type=int, default=0)
    action.add_argument('--output', type=Path, required=True)
    action = sub.add_parser('benchmark', help='repeat sequential iperf trials with host counter snapshots')
    action.add_argument('topology', type=Path)
    action.add_argument('--source', required=True)
    action.add_argument('--target', required=True)
    action.add_argument('--networks', nargs='+', default=['underlay'])
    action.add_argument('--protocol', choices=['tcp','udp'], default='udp')
    action.add_argument('--duration', type=int, default=10)
    action.add_argument('--repeats', type=int, default=3)
    action.add_argument('--rates', nargs='+', type=int, default=[1000000])
    action.add_argument('--sizes', nargs='+', type=int, default=[1200])
    action.add_argument('--streams', nargs='+', type=int, default=[1])
    action.add_argument('--reverse', action='store_true')
    action.add_argument('--perf', action='store_true', help='collect host-wide cycles/instructions via sudo perf')
    action.add_argument('--port', type=int, default=25003)
    action.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        topology = yaml.safe_load(args.topology.read_text())
        result = compile_topology(topology)
        selected = getattr(args, 'host', None)
        if selected and not set(selected) <= topology['hosts'].keys():
            raise ValueError('unknown host selector')
        targets = {n:h for n,h in topology['hosts'].items() if not selected or n in selected}
        if selected and getattr(args, 'dry_run', False):
            result['target_hosts'] = list(targets)
        if args.operation == 'sunbeam-inputs':
            result = sunbeam.render(topology, result)
        elif args.operation == 'wireguard-prepare':
            result = wireguard.prepare(topology, result)
        elif args.operation.startswith('wireguard-'):
            result = wireguard.gateway_operation(topology, result, args.operation.split('-')[1])
        elif args.operation == 'latency':
            result = latency.run(topology, result, source=args.source, target=args.target,
                networks=args.networks, sizes=args.sizes, count=args.count,
                interval=args.interval, repeats=args.repeats, seed=args.seed, output=args.output)
        elif args.operation == 'benchmark':
            result = benchmark.run(topology, result, source=args.source, target=args.target,
                networks=args.networks, duration=args.duration, repeats=args.repeats,
                protocol=args.protocol, rates=args.rates, sizes=args.sizes, streams=args.streams,
                reverse=args.reverse, port=args.port, output=args.output, perf=args.perf)
        elif args.operation == 'validate':
            result = validate.validate(topology, result)
        elif args.operation == 'pmtu':
            result = probe.pmtu(topology)
        elif args.operation == 'discover':
            minimum_mbps = topology.get('underlay_preferences', {}).get('preferred_min_speed_mbps', 10000)
            result = {name: remote.discover(host, [h['underlay_address'] for n, h in topology['hosts'].items() if n != name], minimum_mbps)
                      for name, host in topology['hosts'].items()}
        elif args.operation == 'destroy' and not args.dry_run:
            result = {name: remote.agent(host, {'name': topology['name'], 'operation': 'destroy'})
                      for name, host in targets.items()}
        elif args.operation == 'status':
            result = {name: remote.agent(host, {'name': topology['name'], 'operation': 'status'})
                      for name, host in targets.items()}
        elif args.operation == 'apply' and not args.dry_run:
            plan = result
            result = {}
            for name, host in targets.items():
                response = remote.agent(host, {'name': topology['name'], 'operation': 'apply', 'plan': plan['hosts'][name]})
                if 'token' in response:
                    # A fresh SSH connection proves the physical access path is still usable.
                    response = remote.agent(host, {'name': topology['name'], 'operation': 'commit', 'token': response['token']})
                result[name] = response
    except (ValueError, RuntimeError, OSError, yaml.YAMLError) as error:
        parser.exit(2, f'lab-fabric: {error}\n')
    content = yaml.safe_dump(result, sort_keys=False) if args.operation == 'sunbeam-inputs' else json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(content)
    else:
        sys.stdout.write(content)
    if args.operation == 'validate' and not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
