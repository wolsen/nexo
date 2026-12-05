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
    temporary.chmod(0o644 if str(path).startswith('/etc/systemd/') else 0o600)
    temporary.replace(path)


def links():
    return {link['ifname']: link for link in json.loads(run('ip', '-j', '-d', 'link').stdout)}


def remove_obsolete_fdb(previous, desired):
    """Remove only flood entries owned by the previous recorded topology."""
    wanted = {n['vxlan']: set(n['peers']) for n in desired['networks'].values() if n['type'] == 'vxlan'}
    obsolete = {(n['vxlan'], peer) for n in previous['networks'].values() if n['type'] == 'vxlan'
                for peer in n['peers'] if peer not in wanted.get(n['vxlan'], set())}
    if not obsolete:
        return
    current = json.loads(run('bridge', '-j', 'fdb', 'show').stdout)
    for interface, peer in sorted(obsolete):
        if any(row.get('ifname', row.get('dev')) == interface and row.get('dst') == peer
               and row.get('mac') == '00:00:00:00:00:00' for row in current):
            run('bridge', 'fdb', 'del', '00:00:00:00:00:00', 'dev', interface, 'dst', peer, 'self')


def network_drift(plan, current, addresses, fdb):
    """Compare runtime identity and addressing, including both bridge and VTEP."""
    drift = []
    for network in plan['networks'].values():
        if network['type'] != 'vxlan':
            continue
        vx = network['vxlan']
        info = current.get(vx, {}).get('linkinfo', {})
        data = info.get('info_data', {})
        if info.get('info_kind') != 'vxlan' or data.get('id') != network['vni']:
            drift.append('VNI/type ' + vx)
        if data.get('local') != plan['underlay_address'] or data.get('port', data.get('dstport')) != 4789:
            drift.append('VTEP endpoint ' + vx)
        for interface in {vx, network['interface']}:
            if current.get(interface, {}).get('mtu') != network['mtu']:
                drift.append('MTU ' + interface)
        for peer in network['peers']:
            if not any(row.get('ifname', row.get('dev')) == vx and row.get('dst') == peer
                       and row.get('mac') == '00:00:00:00:00:00' for row in fdb):
                drift.append(f'FDB {vx} -> {peer}')
        actual_peers = {row.get('dst') for row in fdb if row.get('ifname', row.get('dev')) == vx
                        and row.get('mac') == '00:00:00:00:00:00' and row.get('dst')}
        for peer in sorted(actual_peers - set(network['peers'])):
            drift.append(f'unexpected FDB {vx} -> {peer}')
        assigned = [a for link in addresses if link['ifname'] == network['interface']
                    for a in link.get('addr_info', []) if a.get('scope') != 'link']
        if network['address']:
            prefix = ipaddress.ip_network(network['cidr']).prefixlen
            if not any(a.get('local') == network['address'] and a.get('prefixlen') == prefix
                       for a in assigned):
                drift.append('address ' + network['interface'])
        elif assigned:
            drift.append('unexpected address ' + network['interface'])
    return drift


def default_routes():
    return {family: json.loads(run('ip', '-'+family, '-j', 'route', 'show', 'default').stdout)
            for family in ('4', '6')}


def generate():
    # Netplan rewrites even unchanged generated files. Preserve their timestamps
    # so networkd reload does not unnecessarily reconfigure physical interfaces.
    previous = {p: (p.read_bytes(), p.stat()) for p in Path('/run/systemd/network').glob('*') if p.is_file()}
    run('netplan', 'generate')
    for path, (content, stat) in previous.items():
        if path.exists() and path.read_bytes() == content:
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def rollback(root, token):
    pending = root / 'pending.json'
    if not pending.exists():
        return
    state = json.loads(pending.read_text())
    if state['token'] != token:
        raise RuntimeError('transaction token mismatch')
    recovery_unit = f'lab-fabric-recover-{root.name}.service'
    recovery_path = '/etc/systemd/system/' + recovery_unit
    if recovery_path in state['backup'] and state['backup'][recovery_path] is None:
        run('systemctl', 'disable', recovery_unit, check=False)
    for path, old in state['backup'].items():
        if old is None:
            Path(path).unlink(missing_ok=True)
        else:
            write(path, old)
    generate()
    run('systemctl', 'daemon-reload')
    run('networkctl', 'reload')
    for interface in reversed(state['created']):
        run('ip', 'link', 'del', 'dev', interface, check=False)
    for interface in state.get('existing', []):
        run('networkctl', 'reconfigure', interface, check=False)
    if state.get('previous_plan'):
        remove_obsolete_fdb(state['plan'], state['previous_plan'])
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
        inspected_plan = request.get('plan') or (state['plan'] if state else None)
        current = links()
        fdb = json.loads(run('bridge','-j','fdb','show').stdout)
        addresses = json.loads(run('ip','-j','address').stdout)
        drift = []
        if inspected_plan:
            for path, content in inspected_plan['files'].items():
                if not Path(path).exists() or Path(path).read_text() != content:
                    drift.append(path)
            for interface in inspected_plan['interfaces']:
                if interface not in current:
                    drift.append(interface)
            drift.extend(network_drift(inspected_plan, current, addresses, fdb))
        return {'installed': state is not None, 'pending': pending.exists(), 'drift': drift,
                'links': current, 'addresses': addresses,
                'routes': json.loads(run('ip','-j','route').stdout),
                'fdb': fdb}
    if operation == 'destroy':
        if (root/'wireguard'/'state.json').exists():
            raise RuntimeError('destroy the owned WireGuard gateway before removing fabric interfaces')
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
        run('systemctl', 'disable', f'lab-fabric-recover-{fabric}.service')
        for path in state['plan']['files']:
            Path(path).unlink(missing_ok=True)
        generate()
        run('systemctl', 'daemon-reload')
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
        for attempt in range(20):
            report = execute({'name': fabric, 'operation': 'status', 'plan': transaction['plan']})
            if not report['drift']:
                break
            time.sleep(0.5)
        if report['drift']:
            raise RuntimeError('configuration did not converge; rollback remains armed: ' + str(report['drift']))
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
    if state:
        report = execute({'name': fabric, 'operation': 'status'})
        if report['drift']:
            raise RuntimeError('existing runtime drift must be resolved before update: ' + str(report['drift']))
    if state and set(state['plan']['interfaces']) != set(plan['interfaces']):
        raise RuntimeError('membership/interface topology changes need explicit migration support')
    if state:
        if state['plan']['underlay_address'] != plan['underlay_address']:
            raise RuntimeError('VTEP address changes require destroy/recreate')
        for name, network in plan['networks'].items():
            old = state['plan']['networks'].get(name, {})
            if network.get('vni') != old.get('vni'):
                raise RuntimeError('VNI changes require destroy/recreate: ' + name)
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
            path.startswith('/etc/systemd/network/10-netplan-lfv') and path.endswith('.network.d/80-lab-fabric.conf')) or (
            path == f'/etc/systemd/system/lab-fabric-recover-{fabric}.service')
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
                   'previous_plan': state['plan'] if state else None,
                   'default_routes': default_routes(),
                   'created': [i for i in plan['interfaces'] if i not in current],
                   'existing': [i for i in plan['interfaces'] if i in current],
                   'backup': {p: Path(p).read_text() if Path(p).exists() else None for p in plan['files']}}
    write(pending, json.dumps(transaction))
    try:
        run('systemd-run', '--unit='+unit, '--on-active=120s', '--timer-property=AccuracySec=1s', '/usr/bin/python3',
            str(root/'agent.py'), 'rollback', str(root), token)
        for path, content in plan['files'].items():
            write(path, content)
        run('systemctl', 'daemon-reload')
        run('systemctl', 'enable', f'lab-fabric-recover-{fabric}.service')
        generate()
        run('networkctl', 'reload')
        for interface in plan['interfaces']:
            for _ in range(20):
                if interface in links():
                    break
                time.sleep(0.25)
            run('networkctl', 'reconfigure', interface)
        if state:
            remove_obsolete_fdb(state['plan'], plan)
        if default_routes() != transaction['default_routes']:
            raise RuntimeError('default routes changed during apply')
    except Exception:
        rollback(root, token)
        raise
    return {'token': token, 'rollback_seconds': 120}


if __name__ == '__main__':
    try:
        if len(sys.argv) > 1 and sys.argv[1] == 'recover':
            recovery_root = Path(sys.argv[2])
            recovery_state = json.loads((recovery_root/'pending.json').read_text())
            rollback(recovery_root, recovery_state['token'])
        elif len(sys.argv) > 1 and sys.argv[1] == 'rollback':
            rollback(Path(sys.argv[2]), sys.argv[3])
        else:
            print(json.dumps(execute(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(1)
