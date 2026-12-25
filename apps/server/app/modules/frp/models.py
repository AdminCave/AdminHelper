# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import secrets
from typing import Any

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import deferred, relationship

from app.core.database import Base
from app.core.secretbox import SealedString
from app.core.time import iso_utc, utc_now_sql
from app.modules.connections.models import shown_name


class FrpServerConfig(Base):
    __tablename__ = "frp_server_config"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    server_addr = Column(String, nullable=False)  # e.g. "frps.example.net"
    bind_port = Column(Integer, default=7000)
    vhost_https_port = Column(Integer, nullable=True)  # e.g. 443
    # The sealed columns load on first access, not with the row (R-2000): a value that no longer
    # opens (SECRET_KEY changed) then fails only where the secret is read, while lists, deletes
    # and setting a new value keep working.
    auth_token = deferred(Column(SealedString("frp_server_config.auth_token"), nullable=False))
    subdomain_host = Column(String, nullable=True)  # e.g. "ops.example.net"
    max_ports_per_client = Column(Integer, nullable=True)
    dashboard_port = Column(Integer, nullable=True)  # frps web dashboard
    dashboard_user = Column(String, nullable=True)
    dashboard_password = deferred(
        Column(SealedString("frp_server_config.dashboard_password"), nullable=True)
    )
    extra_config = Column(String, nullable=True)  # JSON for additional frps.toml fields
    created_at = Column(DateTime, server_default=utc_now_sql())
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())

    tunnels = relationship(
        "FrpTunnel",
        backref="frp_config",
        # Not eager: every config load (config-hash on each agent timer run) would read all
        # tunnels of all servers (R-2002). Who needs them loads them (selectinload).
        foreign_keys="FrpTunnel.frp_config_id",
        # The FK cascades in the DB. "all": with True the ORM would load the tunnels on
        # delete and null their frp_config_id (NOT NULL) before the DELETE (R-1310).
        passive_deletes="all",
    )

    def to_dict(self, include_tunnels: bool = False, mask_secrets: bool = False) -> dict[str, Any]:
        # mask_secrets: GET responses must never echo auth.token / dashboard
        # password back to the client (they end up in the frps.toml the server
        # generates, the client never needs them read back). Returned as None,
        # not "", so the frontend's "auto-generated" placeholder shows and a
        # PUT can distinguish "unchanged" from "set to empty".
        result = {
            "id": self.id,
            "name": self.name,
            "serverAddr": self.server_addr,
            "bindPort": self.bind_port,
            "vhostHttpsPort": self.vhost_https_port,
            "authToken": None if mask_secrets else self.auth_token,
            "subdomainHost": self.subdomain_host,
            "maxPortsPerClient": self.max_ports_per_client,
            "dashboardPort": self.dashboard_port,
            "dashboardUser": self.dashboard_user,
            "dashboardPassword": None if mask_secrets else self.dashboard_password,
            "extraConfig": json.loads(self.extra_config) if self.extra_config else None,
            "createdAt": iso_utc(self.created_at),
            "updatedAt": iso_utc(self.updated_at),
        }
        if include_tunnels:
            result["tunnels"] = [t.to_dict(mask_secrets=mask_secrets) for t in self.tunnels]
        return result


class FrpTunnel(Base):
    __tablename__ = "frp_tunnels"
    # A given STCP visitor_port may be bound by at most one tunnel — two
    # tunnels on the same port would generate a conflicting visitor.toml. The
    # partial unique index also holds for a writer outside the FRP lock, which the
    # router takes over its read-then-assign. HTTPS tunnels have visitor_port NULL
    # and are excluded.
    __table_args__ = (
        Index(
            "uq_frp_tunnel_visitor_port",
            "visitor_port",
            unique=True,
            postgresql_where=text("tunnel_type = 'stcp' AND visitor_port IS NOT NULL"),
        ),
    )

    id = Column(String, primary_key=True)
    server_id = Column(
        String, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    frp_config_id = Column(
        String, ForeignKey("frp_server_config.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The own text of the display name, '' for none (R-1210). Not the proxy name: frpc and the
    # visitor know a tunnel by its ID.
    name = Column(String, nullable=False)
    tunnel_type = Column(String, nullable=False)  # "stcp" or "https"
    protocol = Column(String, nullable=False)  # "ssh", "rdp", "web"
    local_ip = Column(String, default="127.0.0.1")
    local_port = Column(Integer, nullable=False)
    # STCP only; loads on first access, like the secrets of FrpServerConfig.
    secret_key = deferred(Column(SealedString("frp_tunnels.secret_key"), nullable=True))
    custom_domains = Column(String, nullable=True)  # HTTPS only, comma-separated
    visitor_port = Column(Integer, nullable=True)  # local port on the admin PC (STCP)
    connection_id = Column(
        String, ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    enabled = Column(Boolean, default=True)
    extra_config = Column(String, nullable=True)  # JSON
    tags = Column(String, nullable=True)  # JSON array
    created_at = Column(DateTime, server_default=utc_now_sql())

    @staticmethod
    def generate_secret() -> str:
        return secrets.token_urlsafe(32)

    def display_name(self) -> str:
        """The name every client shows (R-1210): "{server} · {own text|SSH|RDP|Web} (FRP)"."""
        server = self.target_server
        if server is None:
            return self.name or self.id
        return shown_name(server.name, self.name or "", self.protocol or "", True)

    def to_dict(self, mask_secrets: bool = False) -> dict[str, Any]:
        # mask_secrets: JSON responses carry secretKey as None; the secret is only
        # needed in the generated TOML and the provisioning, which read the attribute.
        return {
            "id": self.id,
            "serverId": self.server_id,
            "frpConfigId": self.frp_config_id,
            "name": self.display_name(),
            "label": self.name or "",
            "tunnelType": self.tunnel_type,
            "protocol": self.protocol,
            "localIp": self.local_ip,
            "localPort": self.local_port,
            "secretKey": None if mask_secrets else self.secret_key,
            "customDomains": self.custom_domains,
            "visitorPort": self.visitor_port,
            "connectionId": self.connection_id,
            "enabled": self.enabled,
            "extraConfig": json.loads(self.extra_config) if self.extra_config else None,
            "tags": json.loads(self.tags) if self.tags else [],
            "createdAt": iso_utc(self.created_at),
        }
