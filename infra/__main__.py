"""Entry point: `pulumi preview --stack dev`. Each module owns one layer."""

import config
import database
import github_oidc
import network
import service

cfg = config.load()
net = network.build(cfg)
db = database.build(cfg, net)
svc = service.build(cfg, net, db)
github_oidc.build(cfg, svc)
