import json,os,subprocess,tempfile,time,threading,contextlib,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
from websockets.sync.client import unix_connect
b='/usr/lib/chatgpt/resources/codex'
marker='CL-U24-OK'
class Mock(BaseHTTPRequestHandler):
    n=0
    def log_message(self,*a): pass
    def do_POST(self):
        raw=self.rfile.read(int(self.headers.get('Content-Length',0)))
        if not self.path.endswith('/responses') or b'CL-LOCAL-TEST' not in raw:
            self.send_error(400);return
        Mock.n+=1
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        item=dict(type='message',id='msg_1',role='assistant',content=[],status='in_progress')
        def emit(kind,**k):
            self.wfile.write(('event: '+kind+'\ndata: '+json.dumps(dict(type=kind,**k))+'\n\n').encode());self.wfile.flush()
        emit('response.created',response=dict(id='r1',status='in_progress'))
        emit('response.output_item.added',item=item,output_index=0)
        for x in ['CL-U24-','OK']:
            emit('response.output_text.delta',item_id='msg_1',output_index=0,content_index=0,delta=x);time.sleep(.15)
        item.update(status='completed',content=[dict(type='output_text',text=marker)])
        emit('response.output_item.done',item=item,output_index=0)
        emit('response.completed',response=dict(id='r1',status='completed',output=[item],usage=dict(input_tokens=4,output_tokens=4,total_tokens=8)))
class Peer:
    def __init__(self,ws,label):
        self.ws=ws;self.name=label;self.n=0;self.events=[]
        self.call('initialize',dict(clientInfo=dict(name='codex_link_'+label,title='Codex Link Test',version='0.1.0')))
        self.ws.send(json.dumps(dict(method='initialized',params={})))
    def call(self,method,params):
        self.n+=1
        self.ws.send(json.dumps(dict(id=self.n,method=method,params=params)))
        until=time.monotonic()+10
        while True:
            obj=json.loads(self.ws.recv(timeout=max(.05,until-time.monotonic())))
            if 'method' in obj:self.events.append(obj);continue
            if obj.get('id')==self.n:
                if 'error' in obj:raise RuntimeError(obj['error'])
                return obj['result']
    def finish(self,tid,turn):
        until=time.monotonic()+12
        def same(e):return e['params'].get('threadId')==tid
        while not any(e['method']=='turn/completed' and same(e) for e in self.events):
            self.events.append(json.loads(self.ws.recv(timeout=max(.1,until-time.monotonic()))))
        ev=[e for e in self.events if same(e)]
        done=next(e['params']['turn'] for e in ev if e['method']=='turn/completed')
        delta=[e['params']['delta'] for e in ev if e['method']=='item/agentMessage/delta' and e['params']['turnId']==turn]
        user=any(e['method'] in ['item/started','item/completed'] and e['params']['item']['type']=='userMessage' and 'CL-LOCAL-TEST' in json.dumps(e) for e in ev)
        print('peer',self.name,'user_seen=',user,'delta_count=',len(delta),'text=',repr(''.join(delta)),'same_turn=',done['id']==turn,'status=',done['status'],flush=True)
        if done.get('error'):print('test error',str(done['error'])[:320])
        return user and ''.join(delta)==marker and done['id']==turn and done['status']=='completed'


def verify_bridge(home, env, tid, desktop_peer):
    """Real loopback transport, isolated app-server, synthetic model. Never use desktop HOME."""
    import secrets
    import socket
    from urllib.request import build_opener, ProxyHandler, Request
    from uuid import uuid4
    from unittest.mock import patch

    import uvicorn
    from websockets.sync.client import connect
    from codexlink.api import create_app
    from codexlink.desktop import Desktop
    from codexlink.delivery import Ledger

    assert env["HOME"] == env["CODEX_HOME"] == str(home)
    assert 'base_url = "http://127.0.0.1:' in (home / "config.toml").read_text()
    token = secrets.token_urlsafe()
    headers = {"Authorization": "Bearer " + token}
    adapter = Desktop(home, [tid], writable=[tid], idle=True)
    with patch.dict(os.environ, env, clear=True), socket.socket() as sock:
        app = create_app(
            adapter, Ledger(home / "ledger.sqlite"), token, idle=0.1, active=0.05
        )
        sock.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{sock.getsockname()[1]}/api/v1/threads/{tid}"
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        worker = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        worker.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started

            def http(payload=None):
                req = Request(
                    "http://" + address + "/messages",
                    data=json.dumps(payload).encode() if payload else None,
                    headers={**headers, "Content-Type": "application/json"},
                )
                with build_opener(ProxyHandler({})).open(req, timeout=12) as resp:
                    return json.load(resp)

            def listen():
                return connect(
                    "ws://" + address + "/events",
                    additional_headers=headers,
                    proxy=None,
                    open_timeout=4,
                    close_timeout=1,
                )

            with listen() as ws:
                first = json.loads(ws.recv(timeout=4))
                assert (
                    first["type"] == "thread.snapshot"
                    and first["status"] == "completed"
                )
                assert first["thread"]["id"] == tid and first["messages"]
                rev = first["revision"]

                def observe(prompt):
                    nonlocal rev
                    turn = None
                    replied = False
                    end = time.monotonic() + 28
                    while time.monotonic() < end:
                        e = json.loads(
                            ws.recv(timeout=max(0.1, end - time.monotonic()))
                        )
                        assert e["type"] == "thread.updated" and e["base"] == rev
                        rev = e["revision"]
                        for m in e["messages"]:
                            if m["role"] == "user" and prompt in m["text"]:
                                turn = m["turn_id"]
                            if (
                                m["turn_id"] == turn
                                and m["role"] == "assistant"
                                and m["text"] == marker
                            ):
                                replied = True
                        if (
                            turn
                            and replied
                            and e["turn_id"] == turn
                            and e["status"] == "completed"
                        ):
                            return turn
                    raise TimeoutError("no completed turn")

                payload = {
                    "client_id": str(uuid4()),
                    "text": "CL-LOCAL-TEST: from Bridge",
                }
                ack = http(payload)
                assert ack["state"] == "queued" and http(payload) == ack
                queued_turn = observe(payload["text"])
                print("Bridge POST -> queue -> WS: completed, dedup=True", flush=True)
                text = "CL-LOCAL-TEST: sent on desktop"
                turn = desktop_peer.call(
                    "turn/start",
                    dict(threadId=tid, input=[dict(type="text", text=text)]),
                )["turn"]["id"]
                assert observe(text) == turn and turn != queued_turn
                print("desktop -> Bridge WS: completed, same_turn=True", flush=True)
            with listen() as ws:
                recovered = json.loads(ws.recv(timeout=4))
                latest = http()
                assert recovered["messages"] == latest["messages"]
                assert recovered["turn_id"] == turn and recovered["pending"] == 0
                print("Bridge reconnect: history_equal=True pending=0", flush=True)
        finally:
            server.should_exit = True
            worker.join(5)
            assert not worker.is_alive()


def run():
    with tempfile.TemporaryDirectory(dir='.') as d,contextlib.ExitStack() as stack:
        p=Path(d).resolve()
        mock=stack.enter_context(HTTPServer(('127.0.0.1',0),Mock))
        threading.Thread(target=mock.serve_forever,daemon=True).start()
        stack.callback(mock.shutdown)
        sock=str(p/'test.sock')
        (p/'config.toml').write_text(f'''model = "gpt-5.2-codex"
model_provider = "localtest"
approval_policy = "never"
sandbox_mode = "read-only"
check_for_update_on_startup = false
web_search = "disabled"
[analytics]
enabled = false
[model_providers.localtest]
name = "localtest"
base_url = "http://127.0.0.1:{mock.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
''')
        env=dict(HOME=str(p),CODEX_HOME=str(p),PATH='/usr/bin:/bin',LANG='C.UTF-8',NO_PROXY='127.0.0.1,localhost',HTTPS_PROXY='http://127.0.0.1:1',HTTP_PROXY='http://127.0.0.1:1')
        with subprocess.Popen([b,'app-server','--listen','unix://'+sock],cwd=p,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE) as proc:
            try:
                for _ in range(100):
                    if proc.poll() is not None:raise RuntimeError(proc.stderr.read()[:400])
                    if Path(sock).exists():break
                    time.sleep(.05)
                with contextlib.ExitStack() as clients:
                    def new(label):
                        ws=clients.enter_context(unix_connect(sock,open_timeout=3,close_timeout=1))
                        return Peer(ws,label)
                    a=new('desktop_sim');c=new('phone_sim')
                    tid=a.call('thread/start',dict(cwd=str(p),sandbox='read-only',approvalPolicy='never'))['thread']['id']
                    print('B sees A in loaded/list:',tid in c.call('thread/loaded/list',{})['data'],flush=True)
                    seed=a.call('turn/start',dict(threadId=tid,input=[dict(type='text',text='CL-LOCAL-TEST: seed history.')]))['turn']['id']
                    if not a.finish(tid,seed):return 1
                    assert c.call('thread/resume',dict(threadId=tid,excludeTurns=True))['thread']['id']==tid
                    for driver in [c,a]:
                        a.events=[];c.events=[]
                        turn=driver.call('turn/start',dict(threadId=tid,input=[dict(type='text',text='CL-LOCAL-TEST: reply CL-U24-OK only.')]))['turn']['id']
                        print('sender:',driver.name,flush=True)
                        passed=[x.finish(tid,turn) for x in (a,c)]
                        if not all(passed):return 1
                    verify_bridge(p, env, tid, a)
                    print('local_mock_requests=',Mock.n)
                    return 0 if Mock.n==5 else 1
            finally:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill()
if __name__=='__main__':sys.exit(run())
