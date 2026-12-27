"""The one way a test starts a server. Not a test itself."""
import threading


def start(server):
    """Let it answer on a thread. shutdown() waits for the server's next look, which is half a second away by default."""
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


def serve(test, server):
    """start() it, closed again when the test is over. The server itself."""
    start(server)
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server
