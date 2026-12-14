"""Standard-library client for local agents. Credentials are never printed."""
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from gate.control import MAX_COMMAND_WAIT_MS, runtime_directory

class GateClient:
    def __init__(self, manifest=None):
        config=json.loads(Path(manifest or runtime_directory()/'control.json').read_text())
        url=urlsplit(config['url'])
        if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost') or not url.port:
            raise ValueError('GATE manifest must refer to a local HTTP service')
        self.url=config['url']
        self._token=config['token']
        self._wait_ms = min(MAX_COMMAND_WAIT_MS, config.get('max_command_wait_ms', 0))
    def request(self,path,payload=None,*,wait_ms=0):
        if not path.startswith('/v1/') or '?' in path or '#' in path:
            raise ValueError('Use a /v1/ API path')
        data=json.dumps(payload).encode() if payload is not None else None
        headers={'Authorization':'Bearer '+self._token}
        if data is not None:headers['Content-Type']='application/json'
        if wait_ms:
            headers['X-GATE-Wait-Ms'] = str(wait_ms)
        with urlopen(Request(self.url+path,data=data,headers=headers),timeout=5) as response:
            return json.load(response)
    def submit(self,action,**args):
        return self.request('/v1/commands',dict(action=action,**args))
    def command(self,action,timeout=30,**args):
        accepted=self.submit(action,**args)
        deadline=time.monotonic()+timeout
        while (remaining := deadline - time.monotonic()) > 0:
            wait_ms = int(min(self._wait_ms, remaining * 1000))
            status = self.request(accepted['status_url'], wait_ms=wait_ms)
            if status['state']=='succeeded':return status
            if status['state']=='failed':raise RuntimeError(status['error'])
            if not wait_ms:  # Older services only support polling.
                time.sleep(max(0, min(.1, deadline - time.monotonic())))
        raise TimeoutError(f"Command {accepted['id']} has not completed; it may still run")
