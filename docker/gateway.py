"""Publish the pinned upstream daemon on the private Compose network."""

import runpy

pool = runpy.run_path("/usr/local/bin/agy-pool")
daemon = pool["start_proxy_daemon"]
server_type = pool["ThreadedHTTPServer"]


class ContainerGateway(server_type):
    def __init__(self, address, handler):
        super().__init__(("0.0.0.0", address[1]), handler)


daemon.__globals__["ThreadedHTTPServer"] = ContainerGateway
daemon(foreground=True)
