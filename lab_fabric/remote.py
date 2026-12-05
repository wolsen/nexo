"""SSH transport with per-project host-key storage and bounded commands."""
import json
from pathlib import Path
import re
import shlex
import subprocess
from . import underlay


def ssh_args(host):
    address = host.get('ssh_address', host['underlay_address'])
    user = host.get('ssh_user', 'ubuntu')
    if not re.fullmatch('[a-z_][a-z0-9_-]*', user):
        raise ValueError('invalid SSH user')
    private = Path('.private')
    private.mkdir(mode=0o700, exist_ok=True)
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
            '-o', 'StrictHostKeyChecking=accept-new',
            '-o', 'UserKnownHostsFile='+str(private.resolve()/'known_hosts'),
            user+'@'+address]


def command(host, args, *, data=None, timeout=60):
    try:
        result = subprocess.run(ssh_args(host) + [shlex.join(args)], input=data,
                                text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'SSH command to {host.get("ssh_address", host["underlay_address"])} timed out after {timeout}s') from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or
                           f'SSH command to {host.get("ssh_address", host["underlay_address"])} failed with exit code {result.returncode}')
    return result.stdout


def agent(host, request):
    source = Path(__file__).with_name('agent.py').read_text()
    if request['operation'] == 'apply':
        request = dict(request, agent_source=source)
    return json.loads(command(host, ['sudo','-n','python3','-c',source],
                              data=json.dumps(request), timeout=90))


def discover(host, peers, minimum_mbps=10000):
    script = '''import json,subprocess,sys
peers=json.load(sys.stdin)
def run(args):
 p=subprocess.run(args,capture_output=True,text=True)
 return {"returncode":p.returncode,"stdout":p.stdout,"stderr":p.stderr}
commands={"addresses":["ip","-j","address"],"links":["ip","-j","-d","link"],
"routes":["ip","-j","route"],"kernel":["uname","-a"],"cpu":["lscpu","-J"],
"disks":["lsblk","-J","-b","-o","NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS"],
"netplan":["sudo","-n","netplan","get"],"hostname":["hostname","-f"]}
output={name:run(cmd) for name,cmd in commands.items()}
output["peer_routes"]={peer:run(["ip","-j","route","get",peer]) for peer in peers}
print(json.dumps(output))'''
    result = json.loads(command(host, ['python3','-c',script], data=json.dumps(peers)))
    inventory = json.loads(command(host, ['python3','-c',underlay.INVENTORY],
                                   data=json.dumps({'peers': peers})))
    result['physical_network_inventory'] = inventory
    result['underlay_selection'] = underlay.assess(inventory, host['underlay_address'],
                                                 peers, minimum_mbps)
    return result
