import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from lab_fabric import remote
import yaml
hosts=yaml.safe_load(Path('examples/sunbeam-baseline.yaml').read_text())['hosts']
pods=json.loads(remote.command(hosts['blades'],['sudo','k8s','kubectl','get','pods','-A','-o','json'],timeout=60))['items']
by_ip={p['status'].get('podIP'):{'namespace':p['metadata']['namespace'],'name':p['metadata']['name'],'uid':p['metadata']['uid'],'created':p['metadata']['creationTimestamp'],'node':p['spec'].get('nodeName'),'owners':p['metadata'].get('ownerReferences',[])} for p in pods if not p['spec'].get('hostNetwork') and p['status'].get('podIP')}
script=r'''import json,subprocess
out=[]
for item in json.loads(subprocess.check_output(['ip','-j','netns','list'],text=True)):
 def get(args):return json.loads(subprocess.check_output(['ip','netns','exec',item['name'],'ip','-j']+args,text=True))
 try:
  links=get(['-4','address']);routes=get(['route'])
 except subprocess.CalledProcessError:continue
 out.append({'namespace':item['name'],'links':[{'interface':l['ifname'],'mtu':l['mtu'],'addresses':[i['local'] for i in l.get('addr_info',[]) if i.get('scope')=='global']} for l in links],'routes':routes})
print(json.dumps(out))'''
result=[]
for name in ('blades','jasperoid'):
 inventory=json.loads(remote.command(hosts[name],['sudo','-n','python3','-c',script],timeout=120))
 for item in inventory:
  ips=[ip for link in item['links'] for ip in link['addresses']]
  pod=next((by_ip[ip] for ip in ips if ip in by_ip),None)
  if not pod:continue
  mtus=[m['mtu'] for r in item['routes'] if r.get('dst')=='default' for m in r.get('metrics',[]) if 'mtu' in m]
  result.append({'host':name,'pod':pod,'network':item,'default_route_mtus':mtus,'stale_for_nested_path':not mtus or any(m>1400 for m in mtus)})
Path(sys.argv[1]).write_text(json.dumps(result,indent=2)+'\n')
print('Inventory:',len(result),'pods')
for x in result:
 if x['stale_for_nested_path']:print(x['host'],x['pod']['namespace'],x['pod']['name'],x['default_route_mtus'],[(o['kind'],o['name']) for o in x['pod']['owners']])
