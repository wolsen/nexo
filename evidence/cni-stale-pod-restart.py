import json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from lab_fabric import remote
host={'underlay_address':'10.241.26.11'}
base=['sudo','k8s','kubectl']
plan=json.loads(Path('evidence/cni-stale-pod-restart-plan.json').read_text())
results=[]
def save():Path('evidence/cni-stale-pod-restarts.json').write_text(json.dumps(results,indent=2)+'\n')
for item in plan:
 if item['kind']=='daemonset':continue
 args=base+['-n',item['namespace']]
 current=json.loads(remote.command(host,args+['get',item['kind'],item['name'],'-o','json'],timeout=60))
 assert current['metadata']['uid']==item['uid'],'Workload identity changed'
 result={'namespace':item['namespace'],'kind':item['kind'],'name':item['name']}
 result['restart']=remote.command(host,args+['rollout','restart',item['kind']+'/'+item['name']],timeout=60)
 results.append(result);save();print(result['restart'].strip(),flush=True)
 result['ready']=remote.command(host,args+['rollout','status',item['kind']+'/'+item['name'],'--timeout=180s'],timeout=210)
 save();print(result['ready'].strip(),flush=True)
old=json.loads(Path('evidence/cni-pod-mtu-inventory-before.json').read_text())
for item in old:
 pod=item['pod']
 if not item['stale_for_nested_path'] or not any(o['kind']=='DaemonSet' and o['name']=='ck-storage-rawfile-csi-node' for o in pod['owners']):continue
 args=base+['-n',pod['namespace']]
 current=json.loads(remote.command(host,args+['get','pod',pod['name'],'-o','json'],timeout=60))
 assert current['metadata']['uid']==pod['uid'],'Pod identity changed'
 owner=next(o for o in pod['owners'] if o['kind']=='DaemonSet')
 result={'namespace':pod['namespace'],'kind':'Pod','name':pod['name'],'node':pod['node'],'old_uid':pod['uid']}
 result['restart']=remote.command(host,args+['delete','pod',pod['name'],'--wait=true','--timeout=90s'],timeout=120)
 results.append(result);save();print(result['restart'].strip(),flush=True)
 for _ in range(36):
  pods=json.loads(remote.command(host,args+['get','pods','--field-selector','spec.nodeName='+pod['node'],'-o','json'],timeout=50))['items']
  ready=[p for p in pods if p['metadata']['uid']!=pod['uid'] and any(o.get('uid')==owner['uid'] for o in p['metadata'].get('ownerReferences',[])) and any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[]))]
  if ready:
   result['replacement']={'name':ready[0]['metadata']['name'],'uid':ready[0]['metadata']['uid'],'ip':ready[0]['status'].get('podIP')};save();print('Replacement ready on '+pod['node'],flush=True);break
  time.sleep(5)
 else:raise RuntimeError('CSI replacement did not become Ready on '+pod['node'])
