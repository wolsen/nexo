"""Root-only owner-scoped WireGuard gateway lifecycle."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def run(*args,check=True):
    p=subprocess.run(args,capture_output=True,text=True)
    if check and p.returncode:raise RuntimeError(args[0]+' failed: '+p.stderr.strip())
    return p


def sha(content):return hashlib.sha256(content.encode()).hexdigest()


def write(path,content,mode=0o600):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('w') as f:p.chmod(mode);f.write(content)


def cleanup(state):
    run('systemctl','disable','--now',state['wg_unit'],check=False)
    run('systemctl','disable','--now',state['firewall_unit'],check=False)
    run('nft','delete','table','inet',state['table'],check=False)
    for path,digest in state['files'].items():
        p=Path(path)
        if p.exists():
            if sha(p.read_text())!=digest:raise RuntimeError('refusing to remove changed file: '+path)
            p.unlink()
    run('systemctl','daemon-reload')
    run('sysctl','-w','net.ipv4.ip_forward='+state['previous_forwarding'])


def execute(req):
    name=req['name']
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}',name):raise ValueError('invalid fabric name')
    root=Path('/var/lib/lab-fabric')/name/'wireguard';state_file=root/'state.json'
    state=json.loads(state_file.read_text()) if state_file.exists() else None
    op=req['operation']
    if op=='status':
        if not state:return {'installed':False}
        drift=[p for p,h in state['files'].items() if not Path(p).exists() or sha(Path(p).read_text())!=h]
        link=run('ip','-j','link','show',state['interface'],check=False)
        config=Path('/etc/wireguard/'+state['interface']+'.conf')
        if not link.returncode and config.exists():
            expected=dict(re.findall(r'^(MTU|ListenPort|PublicKey|AllowedIPs) = (.+)$',config.read_text(),re.M))
            if json.loads(link.stdout)[0]['mtu']!=int(expected['MTU']):drift.append('WireGuard MTU')
            if run('wg','show',state['interface'],'listen-port',check=False).stdout.strip()!=expected['ListenPort']:drift.append('WireGuard listen port')
            allowed=run('wg','show',state['interface'],'allowed-ips',check=False).stdout.split()
            if allowed!=[expected['PublicKey'],expected['AllowedIPs']]:drift.append('WireGuard peer/AllowedIPs')
        elif link.returncode:drift.append('WireGuard interface missing')
        if run('nft','list','table','inet',state['table'],check=False).returncode:drift.append('firewall table missing')
        return {'installed':True,'drift':drift,
            'wireguard':run('wg','show',state['interface'],'latest-handshakes',check=False).stdout,
            'service':run('systemctl','is-active',state['wg_unit'],check=False).stdout.strip()}
    if op=='destroy':
        if not state:return {'unchanged':True}
        cleanup(state);state_file.unlink();return {'destroyed':True,'private_keys_retained':True}
    if op!='apply':raise ValueError('unsupported WireGuard operation')
    if state:
        result=execute({'name':name,'operation':'status'})
        if result['drift'] or result['service']!='active':raise RuntimeError('gateway drift; inspect before retrying')
        if state['plan_digest']!=sha(json.dumps(req['plan'],sort_keys=True)):raise RuntimeError('gateway changes require destroy/recreate')
        return {'unchanged':True}
    plan=req['plan'];iface=plan['interface'];table=plan['table']
    if iface!='lfwg'+name[:11] or table!='lab_fabric_'+name.replace('-','_'):raise ValueError('invalid gateway resource identity')
    if run('ip','link','show',iface,check=False).returncode==0:raise RuntimeError('WireGuard interface already exists')
    if run('nft','list','table','inet',table,check=False).returncode==0:raise RuntimeError('firewall table already exists')
    key=(root/'gateway.key').read_text().strip()
    wg_unit='wg-quick@'+iface+'.service';firewall_unit='lab-fabric-wg-'+name+'.service'
    nftpath='/etc/nftables.d/lab-fabric-'+name+'.nft'
    service=f'''[Unit]
Description=Scoped lab WireGuard forwarding
Before={wg_unit}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/sysctl -w net.ipv4.ip_forward=1
ExecStart=/usr/sbin/nft -f {nftpath}
ExecStop=-/usr/sbin/nft delete table inet {table}

[Install]
WantedBy=multi-user.target
'''
    files={'/etc/wireguard/'+iface+'.conf':plan['gateway_config'].replace('PRIVATE_KEY',key),
        nftpath:plan['nft'],'/etc/systemd/system/'+firewall_unit:service,
        '/etc/systemd/system/'+wg_unit+'.d/lab-fabric.conf':f'[Unit]\nRequires={firewall_unit}\nAfter={firewall_unit}\n'}
    for path in files:
        if Path(path).exists():raise RuntimeError('gateway file conflict: '+path)
    state={'interface':iface,'table':table,'wg_unit':wg_unit,'firewall_unit':firewall_unit,
        'previous_forwarding':Path('/proc/sys/net/ipv4/ip_forward').read_text().strip(),
        'files':{p:sha(c) for p,c in files.items()},'plan_digest':sha(json.dumps(plan,sort_keys=True))}
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    write(state_file,json.dumps(state,indent=2))
    try:
        for path,content in files.items():write(path,content,0o644 if path.startswith('/etc/systemd/') else 0o600)
        run('nft','--check','--file',nftpath)
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now',firewall_unit)
        run('systemctl','enable','--now',wg_unit)
    except Exception:
        cleanup(state);state_file.unlink();raise
    return {'installed':True,'interface':iface,'return_path':plan['return_path']}


if __name__=='__main__':
    try:print(json.dumps(execute(json.load(sys.stdin))))
    except Exception as e:print(json.dumps({'error':str(e)}));sys.exit(1)
