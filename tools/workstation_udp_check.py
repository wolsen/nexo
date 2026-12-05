#!/usr/bin/env python3
"""Full-MTU datagram checks through the already-activated workstation tunnel."""
import concurrent.futures,json,socket,sys,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command
import argparse
p=argparse.ArgumentParser();p.add_argument("--mtu",type=int,default=1280);p.add_argument("--output",default="evidence/workstation-wireguard-udp-1280.json");a=p.parse_args()
result={}
for address in ['10.231.100.11','10.231.106.13']:
 marker='/tmp/lab-fabric-udp-'+uuid.uuid4().hex
 server=r'''import socket,time,json,sys
from pathlib import Path
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind((sys.argv[1],25004));s.settimeout(1)
end=time.monotonic()+45;peers=[];started=time.time();Path(sys.argv[2]).touch()
while time.monotonic()<end:
 try:
  data,peer=s.recvfrom(65535);peers.append(peer);s.sendto(data,peer)
 except socket.timeout:pass
Path(sys.argv[2]).unlink(missing_ok=True)
print(json.dumps({'received':len(peers),'peers':peers,'started_unix':started}))'''
 underlay='10.241.26.11' if address.endswith('.11') else '10.241.4.44'
 with concurrent.futures.ThreadPoolExecutor() as pool:
  future=pool.submit(command,{'underlay_address':underlay},['python3','-c',server,address,marker],timeout=60)
  command({'underlay_address':underlay},['sh','-c',f'for i in 1 2 3 4 5; do test -e {marker} && exit 0; sleep 1; done; exit 1'],timeout=15)
  started=time.time()
  s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('10.231.254.2',0));s.settimeout(.5)
  s.setsockopt(socket.IPPROTO_IP,10,2) # Linux IP_MTU_DISCOVER=IP_PMTUDISC_DO
  replies=[];errors=[]
  for i in range(10):
   data=i.to_bytes(4,'big')+b'x'*(a.mtu-32)
   try:
    s.sendto(data,(address,25004));response,peer=s.recvfrom(65535);replies.append(response==data)
   except OSError as e:errors.append(str(e))
   time.sleep(.2)
  try:s.sendto(b'x'*(a.mtu-27),(address,25004));oversize='unexpectedly sent'
  except OSError as e:oversize=str(e)
  s.close()
  result[address]={'client_started_unix':started,'ip_packet_bytes':a.mtu,'successful_replies':sum(replies),'errors':errors,'oversize_result':oversize,'server':json.loads(future.result())}
 Path(a.output).write_text(json.dumps(result,indent=2));print(address,result[address],flush=True)
