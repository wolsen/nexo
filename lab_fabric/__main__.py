import argparse
import json
import sys
from pathlib import Path

import yaml

from .plan import PlanError, compile_topology
from . import remote, probe, validate


def main():
    parser = argparse.ArgumentParser(prog='lab-fabric')
    sub = parser.add_subparsers(dest='operation', required=True)
    plan = sub.add_parser('plan', help='validate topology and render virtual-only configuration')
    plan.add_argument('topology', type=Path)
    plan.add_argument('--output', type=Path)
    for operation in ['discover', 'pmtu', 'validate', 'apply', 'status', 'destroy']:
        action = sub.add_parser(operation)
        action.add_argument('topology', type=Path)
        action.add_argument('--output', type=Path)
        if operation in ('apply', 'destroy'):
            action.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        topology = yaml.safe_load(args.topology.read_text())
        result = compile_topology(topology)
        if args.operation == 'validate':
            result = validate.validate(topology, result)
        elif args.operation == 'pmtu':
            result = probe.pmtu(topology)
        elif args.operation == 'discover':
            result = {name: remote.discover(host, [h['underlay_address'] for n, h in topology['hosts'].items() if n != name])
                      for name, host in topology['hosts'].items()}
        elif args.operation == 'destroy' and not args.dry_run:
            result = {name: remote.agent(host, {'name': topology['name'], 'operation': 'destroy'})
                      for name, host in topology['hosts'].items()}
        elif args.operation == 'status':
            result = {name: remote.agent(host, {'name': topology['name'], 'operation': 'status'})
                      for name, host in topology['hosts'].items()}
        elif args.operation == 'apply' and not args.dry_run:
            plan = result
            result = {}
            for name, host in topology['hosts'].items():
                response = remote.agent(host, {'name': topology['name'], 'operation': 'apply', 'plan': plan['hosts'][name]})
                if 'token' in response:
                    # A fresh SSH connection proves the physical access path is still usable.
                    response = remote.agent(host, {'name': topology['name'], 'operation': 'commit', 'token': response['token']})
                result[name] = response
    except (ValueError, RuntimeError, OSError, yaml.YAMLError) as error:
        parser.exit(2, f'lab-fabric: {error}\n')
    content = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(content)
    else:
        sys.stdout.write(content)
    if args.operation == 'validate' and not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
