"""Root-side transaction agent; standard library only, delivered over SSH."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


def run(*command, check=True):
    result = subprocess.run(command, text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f'{command[0]} failed: {result.stderr.strip()}')
    return result


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.new')
    temporary.write_text(content)
    temporary.chmod(0o600)
    temporary.replace(path)


def links():
    return {link['ifname']: link for link in json.loads(run('ip', '-j', '-d', 'link').stdout)}


def default_routes():
    return json.loads(run('ip', '-j', 'route', 'show', 'default').stdout)


def rollback(root, token):
    pending = root / 'pending.json'
    if not pending.exists():
        return
    state = json.loads(pending.read_text())
    if state['token'] != token:
        raise RuntimeError('transaction token mismatch')
    for path, old in state['backup'].items():
        if old is None:
            Path(path).unlink(missing_ok=True)
        else:
            write(path, old)
    run('netplan', 'generate')
    run('networkctl', 'reload')
    for interface in reversed(state['created']):
        run('ip', 'link', 'del', 'dev', interface, check=False)
    for interface in state.get('existing', []):
        run('networkctl', 'reconfigure', interface, check=False)
    pending.unlink()


def execute(request):
    fabric = request['name']
    import re
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}', fabric):
        raise RuntimeError('invalid fabric identifier')
    root = Path('/var/lib/lab-fabric') / fabric
    state_file = root / 'state.json'
    pending = root / 'pending.json'
    operation = request['operation']
    state = json.loads(state_file.read_text()) if state_file.exists() else None
    if operation == 'status':
        current = links()
        fdb = json.loads(run('bridge','-j','fdb','show').stdout)
        addresses = json.loads(run('ip','-j','address').stdout)
        drift = []
        if state:
            for path, content in state['plan']['files'].items():
                if not Path(path).exists() or Path(path).read_text() != content:
                    drift.append(path)
            for interface in state['plan']['interfaces']:
                if interface not in current:
                    drift.append(interface)
            for network in state['plan']['networks'].values():
                if network['type'] != 'vxlan':
                    continue
                for peer in network['peers']:
                    if not any(row.get('dev') == network['vxlan'] and row.get('dst') == peer
                               and row.get('mac') == '00:00:00:00:00:00' for row in fdb):
                        drift.append(f"FDB {network['vxlan']} -> {peer}")
                if current.get(network['interface'], {}).get('mtu') != network['mtu']:
                    drift.append('MTU ' + network['interface'])
                if network['address'] and not any(link['ifname'] == network['interface']
                    and any(a.get('local') == network['address'] for a in link.get('addr_info', []))
                    for link in addresses):
                    drift.append('address ' + network['interface'])
        return {'installed': state is not None, 'pending': pending.exists(), 'drift': drift,
                'links': current, 'addresses': addresses,
                'routes': json.loads(run('ip','-j','route').stdout),
                'fdb': fdb}
    if operation == 'destroy':
        if pending.exists():
            raise RuntimeError('transaction pending; let rollback finish first')
        if not state:
            return {'unchanged': True}
        current = links()
        owned = set(state['plan']['interfaces'])
        for interface in owned:
            master = current.get(interface, {}).get('master')
            if master and master not in owned:
                raise RuntimeError('detach product-owned bridge before destroy: ' + interface)
        for path, content in state['plan']['files'].items():
            if Path(path).exists() and Path(path).read_text() != content:
                raise RuntimeError('refusing to delete modified file: ' + path)
        for path in state['plan']['files']:
            Path(path).unlink(missing_ok=True)
        run('netplan', 'generate')
        run('networkctl', 'reload')
        for interface in reversed(state['plan']['interfaces']):
            if interface in current:
                run('ip', 'link', 'del', 'dev', interface)
        state_file.unlink()
        return {'destroyed': True}
    if operation == 'commit':
        transaction = json.loads(pending.read_text())
        if transaction['token'] != request['token']:
            raise RuntimeError('transaction token mismatch')
        if default_routes() != transaction['default_routes']:
            raise RuntimeError('default routes changed; rollback remains armed')
        write(state_file, json.dumps({'plan': transaction['plan']}, indent=2))
        run('systemctl', 'stop', transaction['unit'] + '.timer', check=False)
        pending.unlink()
        return {'committed': True}
    if operation != 'apply':
        raise RuntimeError('unsupported operation')
    if pending.exists():
        raise RuntimeError('unfinished transaction; wait for rollback before retrying')
    plan = request['plan']
    if state and state['plan'] == plan:
        report = execute({'name': fabric, 'operation': 'status'})
        if not report['drift']:
            return {'unchanged': True}
        raise RuntimeError('drift detected; refusing silent overwrite: ' + str(report['drift']))
    if state and set(state['plan']['interfaces']) != set(plan['interfaces']):
        raise RuntimeError('membership/interface topology changes need explicit migration support')
    current = links()
    oldfiles = state['plan']['files'] if state else {}
    for interface in plan['interfaces']:
        if not re.fullmatch('lf[vb][0-9a-f]{9}', interface):
            raise RuntimeError('invalid owned interface')
        if interface in current and not state:
            raise RuntimeError('interface already exists: ' + interface)
        if interface in current:
            expected = 'vxlan' if interface.startswith('lfv') else 'bridge'
            if current[interface].get('linkinfo',{}).get('info_kind') != expected:
                raise RuntimeError('interface type mismatch: ' + interface)
    for path, content in plan['files'].items():
        allowed = (path.startswith(f'/etc/netplan/80-lab-fabric-{fabric}-') and path.endswith('.yaml')) or (
            path.startswith('/etc/systemd/network/10-netplan-lfv') and path.endswith('.network.d/80-lab-fabric.conf'))
        if not allowed or '..' in path or Path(path).is_symlink():
            raise RuntimeError('invalid owned path: ' + path)
        if Path(path).exists() and (path not in oldfiles or Path(path).read_text() != oldfiles[path]):
            raise RuntimeError('file conflict or drift: ' + path)
    # Verify route source selection before installing any overlay route.
    underlay = request['plan']['underlay_address']
    addresses = json.loads(run('ip','-j','address').stdout)
    if not any(a.get('local') == underlay for link in addresses for a in link.get('addr_info', [])):
        raise RuntimeError('underlay address is not assigned locally')
    for network in plan['networks'].values():
        if network['type'] != 'vxlan':
            continue
        subnet = ipaddress.ip_network(network['cidr'])
        for link in addresses:
            if link['ifname'] in plan['interfaces']:
                continue
            for address in link.get('addr_info', []):
                other = ipaddress.ip_network(f"{address['local']}/{address['prefixlen']}", strict=False)
                if subnet.overlaps(other):
                    raise RuntimeError('overlay overlaps existing interface: ' + link['ifname'])
    token = uuid.uuid4().hex
    unit = f'lab-fabric-rollback-{token}'
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    # Store the exact source so rollback needs neither SSH nor the workstation.
    write(root/'agent.py', request['agent_source'])
    transaction = {'token': token, 'unit': unit, 'plan': plan,
                   'default_routes': default_routes(),
                   'created': [i for i in plan['interfaces'] if i not in current],
                   'existing': [i for i in plan['interfaces'] if i in current],
                   'backup': {p: Path(p).read_text() if Path(p).exists() else None for p in plan['files']}}
    write(pending, json.dumps(transaction))
    try:
        run('systemd-run', '--unit='+unit, '--on-active=120s', '/usr/bin/python3',
            str(root/'agent.py'), 'rollback', str(root), token)
        for path, content in plan['files'].items():
            write(path, content)
        run('netplan', 'generate')
        run('networkctl', 'reload')
        for interface in plan['interfaces']:
            for _ in range(20):
                if interface in links():
                    break
                time.sleep(0.25)
            run('networkctl', 'reconfigure', interface)
        if default_routes() != transaction['default_routes']:
            raise RuntimeError('default routes changed during apply')
    except Exception:
        rollback(root, token)
        raise
    return {'token': token, 'rollback_seconds': 120}


if __name__ == '__main__':
    try:
        if len(sys.argv) > 1 and sys.argv[1] == 'rollback':
            rollback(Path(sys.argv[2]), sys.argv[3])
        else:
            print(json.dumps(execute(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(1)
