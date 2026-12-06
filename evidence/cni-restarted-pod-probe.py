import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from lab_fabric import remote
from lab_fabric.latency import summarize
import yaml
hosts=yaml.safe_load(Path('examples/sunbeam-baseline.yaml').read_text())['hosts']
pods=json.loads(remote.command(hosts['blades'],['sudo','k8s','kubectl','-n','lab-fabric-tests','get','pods','-o','json'],timeout=60))
ips={p['spec']['nodeName']:p['status']['podIP'] for p in pods['items'] if p['status']['phase']=='Running'}
assert set(ips)=={'blades','jasperoid'}
controller=json.loads(remote.command(hosts['blades'],['sudo','k8s','kubectl','-n','kube-system','get','pod','ck-storage-rawfile-csi-controller-0','-o','json'],timeout=60))
ips[controller['spec']['nodeName']]=controller['status']['podIP']
script=r'''import json,subprocess,sys,time,tempfile,signal
req=json.load(sys.stdin)
def run(args,timeout=30):
 p=subprocess.run(args,text=True,capture_output=True,timeout=timeout)
 return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
ns=None;links=None
for item in json.loads(subprocess.check_output(['ip','-j','netns','list'],text=True)):
 a=json.loads(subprocess.check_output(['ip','netns','exec',item['name'],'ip','-j','address'],text=True))
 if any(i.get('local')==req['source_ip'] for l in a for i in l.get('addr_info',[])):
  ns=item['name'];links=a;break
assert ns,'Cannot locate diagnostic pod namespace'
result={'namespace':ns,'links':links,'source_ip':req['source_ip'],'target_ip':req['target_ip'],'probes':[]}
result['host_counters_before']=run(['cat','/proc/net/snmp'])
with tempfile.TemporaryFile(mode='w+') as capture:
 p=subprocess.Popen(['tcpdump','-nn','-l','-vv','-i','lfb607fb3959','-c','200','host '+req['peer_node_ip']+' and ((udp port 8472 and udp[39] = 1) or (ip[6:2] & 0x3fff != 0))'],stdout=capture,stderr=subprocess.PIPE,text=True)
 try:
  time.sleep(1)
  for size in (1200,1372,1373,1422,1472):
   result['probes'].append({'payload':size,**run(['ip','netns','exec',ns,'ping','-n','-M','do','-c','5','-i','.2','-W','2','-s',str(size),req['target_ip']],timeout=20)})
 finally:
  if p.poll() is None:p.send_signal(signal.SIGINT)
  _,err=p.communicate(timeout=10);capture.seek(0)
  result['packet_headers']=capture.read();result['capture_stderr']=err
result['host_counters_after']=run(['cat','/proc/net/snmp'])
print(json.dumps(result))'''
result={'pod_ips':ips,'directions':{}}
for source,target,peer in [('blades','jasperoid','10.231.100.13'),('jasperoid','blades','10.231.100.11')]:
 r=json.loads(remote.command(hosts[source],['sudo','-n','python3','-c',script],data=json.dumps({'source_ip':ips[source],'target_ip':ips[target],'peer_node_ip':peer}),timeout=150))
 for probe in r['probes']:probe['summary']=summarize(probe['stdout'])
 result['directions'][source+'->'+target]=r
 Path(sys.argv[1]).write_text(json.dumps(result,indent=2)+'\n')
 print(source,[(p['payload'],p['returncode'],p['summary']['received']) for p in r['probes']],flush=True)
 print('capture',r['capture_stderr'],flush=True)
