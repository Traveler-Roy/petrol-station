from concurrent.futures import ThreadPoolExecutor
import socket
import threading
import desktop_launcher


def test_concurrent_launchers_hold_distinct_ports(monkeypatch):
    monkeypatch.setattr(desktop_launcher, 'server_ready', lambda url: False)
    barrier=threading.Barrier(3)
    def reserve(_):
        barrier.wait(timeout=5)
        return desktop_launcher.reserve_server_socket(25320,20)
    sockets=[]
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            reservations=list(pool.map(reserve,range(3)))
        sockets=[item[1] for item in reservations]
        assert len({item[0] for item in reservations})==3
        for port,sock,reused in reservations:
            assert sock is not None and not reused
            with socket.socket() as contender:
                try:contender.bind(('127.0.0.1',port))
                except OSError:pass
                else:raise AssertionError('Port reservation was released before server startup')
    finally:
        for sock in sockets:
            if sock:sock.close()


def test_matching_instance_releases_unused_reservation(monkeypatch):
    with socket.socket() as occupied:
        occupied.bind(('127.0.0.1',25351))
        monkeypatch.setattr(desktop_launcher,'server_ready',lambda url:url.endswith(':25351'))
        assert desktop_launcher.reserve_server_socket(25350,2)==(25351,None,True)
        with socket.socket() as unused:unused.bind(('127.0.0.1',25350))
