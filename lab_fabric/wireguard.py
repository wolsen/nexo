"""Render scoped routed WireGuard access without exposing private keys."""
import ipaddress
import json
import re
import subprocess
from pathlib import Path
from .remote import command


def render(topology, plan, gateway_public, workstation_public):
    cfg=topology.get('remote_access',{})
    if cfg.get('enabled',False) is not True:raise ValueError('WireGuard is optional; set remote_access.enabled: true to opt in')
    if cfg.get('type')!='wireguard':raise ValueError('remote_access.type must be wireguard')
    gateway=cfg.get('gateway')
    if gateway not in plan['hosts']:raise ValueError('remote_access.gateway must name a host')
    selected=cfg.get('networks',[])
    if not selected or len(set(selected))!=len(selected):raise ValueError('select unique remote-access networks')
    subnet=ipaddress.ip_network(cfg.get('cidr','10.231.254.0/30'))
    if subnet.version!=4 or subnet.prefixlen!=30:raise ValueError('remote access currently requires an IPv4 /30')
    for host in plan['hosts'].values():
        if ipaddress.ip_address(host['underlay_address']) in subnet:raise ValueError('WireGuard subnet overlaps underlay')
        for network in host['networks'].values():
            if network.get('cidr') and subnet.overlaps(ipaddress.ip_network(network['cidr'])):raise ValueError('WireGuard subnet overlaps fabric')
    port=cfg.get('port',51820)
    if type(port)!=int or not 1024<=port<=65535:raise ValueError('invalid WireGuard port')
    for key in (gateway_public,workstation_public):
        if not re.fullmatch('[A-Za-z0-9+/]{43}=',key):raise ValueError('invalid WireGuard public key')
    endpoint=ipaddress.ip_address(plan['hosts'][gateway]['underlay_address'])
    if endpoint.version!=4:raise ValueError('IPv6 WireGuard endpoint not yet implemented')
    gateway_ip=str(subnet.network_address+1);workstation_ip=str(subnet.network_address+2)
    mtu=cfg.get('mtu')
    if type(mtu)!=int or not 576<=mtu<=1420:raise ValueError('WireGuard MTU must be 576..1420 and verified on the workstation path')
    interface='lfwg'+topology['name'][:11]
    table='lab_fabric_'+topology['name'].replace('-','_')
    cidrs=[];rules=[];local_addresses=[gateway_ip]
    for name in selected:
        network=plan['hosts'][gateway]['networks'].get(name,{})
        if network.get('type')!='vxlan' or not network.get('address'):raise ValueError('gateway needs numbered VXLAN membership: '+name)
        if ipaddress.ip_network(network['cidr']).version!=4:raise ValueError('IPv6 forwarded networks not yet implemented')
        cidrs.append(network['cidr']);local_addresses.append(network['address'])
        rules.append(f'    iifname "{interface}" oifname "{network["interface"]}" ip saddr {workstation_ip} ip daddr {network["cidr"]} snat to {network["address"]}')
    destinations=', '.join(cidrs)
    nft=f'''table inet {table} {{
  chain input {{
    type filter hook input priority -10; policy accept;
    iifname "{interface}" ip daddr {{ {", ".join(local_addresses)} }} accept
    iifname "{interface}" drop
  }}
  chain forward {{
    type filter hook forward priority -10; policy accept;
    iifname "{interface}" ip saddr != {workstation_ip} drop
    iifname "{interface}" ip daddr {{ {destinations} }} accept
    iifname "{interface}" drop
    oifname "{interface}" ct state established,related accept
    oifname "{interface}" drop
  }}
  chain postrouting {{
    type nat hook postrouting priority srcnat; policy accept;
{chr(10).join(rules)}
  }}
}}
'''
    server=f'''[Interface]
Address = {gateway_ip}/30
ListenPort = {port}
PrivateKey = PRIVATE_KEY
MTU = {mtu}

[Peer]
PublicKey = {workstation_public}
AllowedIPs = {workstation_ip}/32
'''
    client=f'''[Interface]
Address = {workstation_ip}/30
PrivateKey = PRIVATE_KEY
MTU = {mtu}

[Peer]
PublicKey = {gateway_public}
Endpoint = {endpoint}:{port}
AllowedIPs = {gateway_ip}/32, {', '.join(cidrs)}
PersistentKeepalive = 25
'''
    return dict(gateway=gateway,interface=interface,table=table,gateway_config=server,
        workstation_config=client,nft=nft,mtu_verified=False,
        return_path='Scoped SNAT to gateway fabric addresses; workstation source is hidden.')


def prepare(topology, plan):
    """Create private keys only in protected files, returning public metadata."""
    # Validate the whole configuration before creating any keys.
    render(topology,plan,'A'*43+'=','A'*43+'=')
    gateway=topology['remote_access']['gateway']
    root=Path('.private/wireguard')/topology['name']
    root.mkdir(parents=True,exist_ok=True,mode=0o700);root.chmod(0o700)
    private=root/'workstation.key'
    if not private.exists():
        with private.open('x') as f:
            private.chmod(0o600)
            f.write(subprocess.check_output(['wg','genkey'],text=True))
    if private.stat().st_mode & 0o077:raise ValueError('workstation private key permissions must be 0600')
    key=private.read_text().strip()
    public=subprocess.check_output(['wg','pubkey'],input=key+'\n',text=True).strip()
    script=r'''import os,pathlib,subprocess,sys,json
name=sys.argv[1];root=pathlib.Path('/var/lib/lab-fabric')/name/'wireguard'
root.mkdir(parents=True,exist_ok=True,mode=0o700);root.chmod(0o700)
p=root/'gateway.key'
if not p.exists():
 with p.open('x') as f:
  p.chmod(0o600);f.write(subprocess.check_output(['wg','genkey'],text=True))
if p.stat().st_mode & 0o077:raise RuntimeError('gateway key permissions must be 0600')
print(subprocess.check_output(['wg','pubkey'],input=p.read_text(),text=True).strip())
'''
    gateway_public=command(topology['hosts'][gateway],['sudo','-n','python3','-c',script,topology['name']]).strip()
    rendered=render(topology,plan,gateway_public,public)
    config=root/(rendered['interface']+'.conf')
    with config.open('w') as f:
        config.chmod(0o600);f.write(rendered['workstation_config'].replace('PRIVATE_KEY',key))
    # This public plan has a placeholder for the remote private key; it is safe to review.
    public_plan=dict(rendered)
    public_plan['workstation_config']='Private configuration written to '+str(config.resolve())
    (root/'gateway-plan.json').write_text(json.dumps(public_plan,indent=2)+'\n')
    return {'prepared':True,'activated':False,'gateway':gateway,
        'workstation_config':str(config.resolve()),'gateway_plan':str((root/'gateway-plan.json').resolve()),
        'workstation_public_key':public,'gateway_public_key':gateway_public,
        'mtu_verified':False,'return_path':rendered['return_path']}


def gateway_operation(topology, plan, operation):
    gateway=topology.get('remote_access',{}).get('gateway')
    if gateway not in topology['hosts']:raise ValueError('remote_access.gateway required')
    req={'name':topology['name'],'operation':operation}
    if operation=='apply':
        if topology.get('remote_access',{}).get('enabled',False) is not True:
            raise ValueError('WireGuard is optional; set remote_access.enabled: true to opt in')
        root=Path('.private/wireguard')/topology['name']
        req['plan']=json.loads((root/'gateway-plan.json').read_text())
    source=Path(__file__).with_name('wireguard_agent.py').read_text()
    return json.loads(command(topology['hosts'][gateway],['sudo','-n','python3','-c',source],data=json.dumps(req)))
