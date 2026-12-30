import health,monitor_health

def test_incident(tmp_path,monkeypatch):
    monkeypatch.setattr(health,'DB',tmp_path/'health.db')
    def broken():raise RuntimeError('secret text')
    monitor_health.probe('Example',lambda:'Ready')
    for _ in range(3):monitor_health.probe('Example',broken)
    monitor_health.probe('Example',lambda:'Ready')
    rows,events=health.snapshot()
    assert len(events)==2 and rows[0][1]=='OK'
    assert 'Recovered' in events[0][2] and 'RuntimeError' in events[1][2]
    assert 'secret text' not in health.report()

def test_relaunch(tmp_path,monkeypatch):
    import socket,requests,time
    monkeypatch.setattr(health,'DB',tmp_path/'test.db')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    script=tmp_path/'isolated.py'
    script.write_text(f"from http.server import HTTPServer,SimpleHTTPRequestHandler\nimport os\nos.chdir({str(tmp_path)!r})\nHTTPServer(('127.0.0.1',{port}),SimpleHTTPRequestHandler).serve_forever()")
    r=monitor_health.Recovery(port,script)
    def ping():
        assert requests.get(f'http://127.0.0.1:{port}/',timeout=1).ok
        return 'Ready'
    try:
        r.check(ping)
        first=r.child
        assert first.poll() is None
        r.check(ping)
        assert first is r.child
        first.terminate();first.wait(5)
        r.check(ping)
        assert r.child is not first and ping()=='Ready'
        r.child.terminate();r.child.wait(5)
        r.attempts=[time.monotonic()]*3
        r.check(ping)
        assert r.paused and r.child.poll() is not None
    finally:
        if r.child and r.child.poll() is None:r.child.terminate();r.child.wait(5)
